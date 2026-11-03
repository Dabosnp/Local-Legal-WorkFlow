import hashlib
import json
import logging
import os
import re

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

OLLAMA_URL = os.environ["OLLAMA_URL"]
QDRANT_URL = os.environ["QDRANT_URL"]
ANONYMIZER_URL = os.environ["ANONYMIZER_URL"]
LITELLM_URL = os.environ["LITELLM_URL"]
LITELLM_KEY = os.environ["LITELLM_MASTER_KEY"]
LOCAL_MODEL = os.environ["LOCAL_MODEL"]
EMBEDDING_MODEL = os.environ["EMBEDDING_MODEL"]
THINK = os.environ["LOCAL_MODEL_THINK"] == "true"
CLOUD_MODEL = "cloud-anonimizzato"  # name shown in Open WebUI
RAG_TOP_K = 5
# Open WebUI sends its background jobs (titles, tags, follow-ups) as chat requests.
WEBUI_TASK_PREFIX = "### Task:"
RAG_INSTRUCTIONS = (
    "Sei l'assistente di uno studio legale. Di seguito trovi estratti dall'archivio dello studio. "
    "Se la domanda riguarda i documenti, rispondi usando solo questi estratti. Non citare i nomi "
    "dei file: le fonti vengono aggiunte automaticamente. Se la risposta non è negli estratti, "
    "rispondi esattamente: \"Non ho trovato questa informazione nell'archivio.\""
)
# Without it the cloud can't tell that "[FULLNAME_3]" in the question (just the surname) is
# "[FULLNAME_1]" in the documents (full name).
FOLDER_INSTRUCTIONS = (
    " Tutti gli estratti provengono dal fascicolo della pratica di cui parla l'utente: "
    "riguardano la persona o la società che l'utente nomina."
)
CLOUD_INSTRUCTIONS = (
    "Nel testo i dati personali sono sostituiti da segnaposto come [FULLNAME_1] o [CF_1]. "
    "Quando ti riferisci a quei dati, riscrivi i segnaposto esattamente come sono."
)
# Joins the conversation into one text, so placeholders are numbered consistently.
MESSAGE_SEPARATOR = "\n\n<<<MESSAGGIO>>>\n\n"
PLACEHOLDER = re.compile(r"\[[A-Z]+_\d+\]")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("core")

app = FastAPI()
# No read timeout: on CPU a local model can take minutes to answer.
client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None))


class AnonymizationError(Exception):
    pass


def message_text(message):
    content = message.get("content") or ""
    if isinstance(content, str):
        return content
    return " ".join(part.get("text", "") for part in content if part.get("type") == "text")


def last_user_text(messages):
    for message in reversed(messages):
        if message.get("role") == "user":
            return message_text(message)
    return ""


async def list_folders():
    """Return the case folders found in the index."""
    response = await client.post(
        f"{QDRANT_URL}/collections/archivio/facet", json={"key": "folder", "limit": 10000}
    )
    if response.status_code == 404:  # Nothing has been indexed yet.
        return []
    response.raise_for_status()
    return [hit["value"] for hit in response.json()["result"]["hits"]]


def mentioned_folder(messages, folders):
    """Return the case folder named in the most recent user message that names one."""
    # Longest names first, so "Rossi Srl" wins over "Rossi".
    folders = sorted(folders, key=len, reverse=True)
    for message in reversed(messages):
        if message.get("role") != "user":
            continue
        text = message_text(message).lower()
        for folder in folders:
            if re.search(rf"(?<!\w){re.escape(folder.lower())}(?!\w)", text):
                return folder
    return None


async def retrieve(question, folder=None):
    """Return the archive chunks closest to the question, only from the folder if given."""
    response = await client.post(
        f"{OLLAMA_URL}/api/embed", json={"model": EMBEDDING_MODEL, "input": question}
    )
    response.raise_for_status()
    query = {"query": response.json()["embeddings"][0], "limit": RAG_TOP_K, "with_payload": True}
    if folder:
        query["filter"] = {"must": [{"key": "folder", "match": {"value": folder}}]}
    response = await client.post(f"{QDRANT_URL}/collections/archivio/points/query", json=query)
    if response.status_code == 404:  # Nothing has been indexed yet.
        return []
    response.raise_for_status()
    return [point["payload"] for point in response.json()["result"]["points"]]


def format_chunk(chunk, with_path=True):
    page = f", pagina {chunk['page']}" if chunk["page"] else ""
    if not with_path:  # Paths hold client names (case folders): never send them to the cloud.
        return f"[Estratto{page}]\n{chunk['text']}"
    return f"[File: {chunk['path']}{page}]\n{chunk['text']}"


def format_sources(chunks, folder=None, whole_archive=False):
    """List the consulted documents from the index data, never from the model's text."""
    lines = []
    for chunk in chunks:
        page = f", pagina {chunk['page']}" if chunk["page"] else ""
        line = f"- {chunk['path']}{page}"
        if line not in lines:
            lines.append(line)
    scope = ""
    if folder:
        scope = f"Ricerca limitata al fascicolo **{folder}**.\n"
    elif whole_archive:
        scope = "Ricerca in **tutto l'archivio**: filtro fascicolo disattivato.\n"
    return "\n\n---\n" + scope + "**Documenti consultati** (dal più pertinente):\n" + "\n".join(lines)


async def anonymize(messages):
    """Return the messages with personal data replaced, and the map to restore it.

    Any failure raises AnonymizationError: the caller must then send nothing to the cloud.
    """
    texts = [message_text(message) for message in messages]
    if any(MESSAGE_SEPARATOR in text for text in texts):
        raise AnonymizationError("separator found in the text")
    try:
        response = await client.post(
            f"{ANONYMIZER_URL}/analyze", json={"text": MESSAGE_SEPARATOR.join(texts)}
        )
        response.raise_for_status()
        body = response.json()
        parts = body["anonymized_text"].split(MESSAGE_SEPARATOR)
        mapping = body["mapping"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise AnonymizationError(type(error).__name__) from error
    if len(parts) != len(messages):
        raise AnonymizationError("message count changed")
    anonymized = [{"role": m["role"], "content": part} for m, part in zip(messages, parts)]
    return anonymized, mapping


class Restorer:
    """Put the original data back in place of the placeholders, also across stream chunks."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.pending = ""

    def restore(self, text):
        return PLACEHOLDER.sub(lambda match: self.mapping.get(match.group(), match.group()), text)

    def feed(self, text):
        text = self.pending + text
        start = text.rfind("[")
        # Hold back a possible placeholder that is not complete yet.
        if start != -1 and "]" not in text[start:] and len(text) - start < 40:
            text, self.pending = text[:start], text[start:]
        else:
            self.pending = ""
        return self.restore(text)

    def flush(self):
        text, self.pending = self.pending, ""
        return self.restore(text)


async def relay_stream(upstream, sources, restorer=None):
    """Relay the model's stream, restoring data and adding the sources before it finishes."""
    async for line in upstream.aiter_lines():
        if line.startswith("data: ") and line != "data: [DONE]":
            data = json.loads(line[6:])
            if data.get("choices"):
                choice = data["choices"][0]
                delta = choice.get("delta") or {}
                if restorer and delta.get("content"):
                    delta["content"] = restorer.feed(delta["content"])
                    line = "data: " + json.dumps(data)
                if choice.get("finish_reason"):
                    tail = (restorer.flush() if restorer else "") + sources
                    if tail:
                        extra = {"index": 0, "delta": {"content": tail}, "finish_reason": None}
                        yield f"data: {json.dumps({**data, 'choices': [extra]})}\n\n"
                    sources, restorer = "", None
        yield line + "\n"


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/v1/models")
async def models():
    return {
        "object": "list",
        "data": [
            {"id": LOCAL_MODEL, "object": "model", "owned_by": "local"},
            {"id": CLOUD_MODEL, "object": "model", "owned_by": "cloud"},
        ],
    }


def error(message, status=502):
    return JSONResponse({"error": {"message": message}}, status)


def read_request(payload):
    """Split our own fields off the request and tell where it must go."""
    # Set by the "Tutto l'archivio" switch in Open WebUI; not forwarded to the models.
    whole_archive = payload.pop("archive_scope", None) == "all"
    # Set by the "Conferma invio al cloud" filter after the user approved the preview.
    confirmation = payload.pop("cloud_confirmation", None)
    question = last_user_text(payload["messages"])
    # Open WebUI background jobs (titles, tags) stay local: no preview to confirm for them.
    webui_task = question.startswith(WEBUI_TASK_PREFIX)
    cloud = payload.get("model") == CLOUD_MODEL and not webui_task
    return question, webui_task, cloud, whole_archive, confirmation


async def add_archive(payload, question, cloud, whole_archive):
    """Put the archive excerpts in front of the conversation and return the sources text."""
    folder = None
    if not whole_archive:
        folder = mentioned_folder(payload["messages"], await list_folders())
    chunks = await retrieve(question, folder)
    # Folder names are often client names: keep them out of the log.
    log.info("retrieved %d chunks%s", len(chunks), " from one case folder" if folder else "")
    if not chunks:
        return ""
    context = "\n\n".join(format_chunk(chunk, with_path=not cloud) for chunk in chunks)
    instructions = RAG_INSTRUCTIONS + (FOLDER_INSTRUCTIONS if folder else "")
    payload["messages"] = [
        {"role": "system", "content": f"{instructions}\n\nESTRATTI:\n{context}"},
        *payload["messages"],
    ]
    return format_sources(chunks, folder, whole_archive)


async def cloud_messages(messages):
    """Return exactly what would go to the cloud, its restore map and its confirmation code."""
    anonymized, mapping = await anonymize(messages)
    outgoing = [{"role": "system", "content": CLOUD_INSTRUCTIONS}, *anonymized]
    text = json.dumps(outgoing, ensure_ascii=False, sort_keys=True)
    return outgoing, mapping, hashlib.sha256(text.encode()).hexdigest()


def format_preview(messages):
    labels = {"system": "ISTRUZIONI ED ESTRATTI", "user": "UTENTE", "assistant": "ASSISTENTE"}
    return "\n\n".join(
        f"--- {labels.get(message['role'], message['role'].upper())} ---\n{message['content']}"
        for message in messages
    )


@app.post("/v1/cloud/preview")
async def cloud_preview(request: Request):
    """Show what a cloud request would send, without sending anything."""
    payload = await request.json()
    question, webui_task, cloud, whole_archive, _ = read_request(payload)
    if not cloud:
        return {"cloud": False}
    try:
        if question:
            await add_archive(payload, question, cloud, whole_archive)
        outgoing, _, confirmation = await cloud_messages(payload["messages"])
    except httpx.HTTPError as failure:
        log.error("retrieval failed (%s)", type(failure).__name__)
        return error("Archivio non raggiungibile")
    except AnonymizationError as failure:
        log.error("anonymization failed (%s): nothing sent to the cloud", failure)
        return error("Anonimizzazione non riuscita: nulla è stato inviato al cloud")
    return {"cloud": True, "preview": format_preview(outgoing), "confirmation": confirmation}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    payload = await request.json()
    question, webui_task, cloud, whole_archive, confirmation = read_request(payload)

    sources = ""
    if question and not webui_task:
        try:
            sources = await add_archive(payload, question, cloud, whole_archive)
        except httpx.HTTPError as failure:
            # Never answer without the archive while the user believes it was consulted.
            log.error("retrieval failed (%s)", type(failure).__name__)
            return error("Archivio non raggiungibile")

    restorer = None
    if cloud:
        try:
            outgoing, mapping, expected = await cloud_messages(payload["messages"])
        except AnonymizationError as failure:
            log.error("anonymization failed (%s): nothing sent to the cloud", failure)
            return error("Anonimizzazione non riuscita: nulla è stato inviato al cloud")
        if confirmation != expected:
            # Only text the user has seen and approved may leave.
            log.warning("cloud request without a matching confirmation: nothing sent")
            return error(
                "Invio al cloud non confermato: nulla è stato inviato. "
                "Riprova e conferma l'anteprima.",
                403,
            )
        log.info("anonymized %d messages, %d values replaced", len(outgoing) - 1, len(mapping))
        restorer = Restorer(mapping)
        payload = {"model": "cloud", "messages": outgoing, "stream": bool(payload.get("stream"))}
        url, headers = f"{LITELLM_URL}/v1/chat/completions", {"Authorization": f"Bearer {LITELLM_KEY}"}
    else:
        payload["model"] = LOCAL_MODEL
        payload["reasoning_effort"] = "high" if THINK else "none"
        url, headers = f"{OLLAMA_URL}/v1/chat/completions", {}

    upstream_request = client.build_request("POST", url, json=payload, headers=headers)
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError:
        name = "Cloud" if cloud else "Ollama"
        return JSONResponse({"error": {"message": f"{name} non raggiungibile"}}, 502)

    if (sources or restorer) and upstream.status_code == 200:
        if not payload.get("stream"):
            await upstream.aread()
            await upstream.aclose()
            data = upstream.json()
            message = data["choices"][0]["message"]
            if restorer:
                message["content"] = restorer.restore(message.get("content") or "")
            message["content"] += sources
            return JSONResponse(data)
        return StreamingResponse(
            relay_stream(upstream, sources, restorer),
            media_type=upstream.headers.get("content-type"),
            background=BackgroundTask(upstream.aclose),
        )

    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
        background=BackgroundTask(upstream.aclose),
    )

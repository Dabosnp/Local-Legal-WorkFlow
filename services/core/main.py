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
    "rispondi esattamente: \"Non ho trovato questa informazione nell'archivio.\"\n\nESTRATTI:\n"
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


async def retrieve(question):
    """Return the archive chunks closest to the question."""
    response = await client.post(
        f"{OLLAMA_URL}/api/embed", json={"model": EMBEDDING_MODEL, "input": question}
    )
    response.raise_for_status()
    response = await client.post(
        f"{QDRANT_URL}/collections/archivio/points/query",
        json={"query": response.json()["embeddings"][0], "limit": RAG_TOP_K, "with_payload": True},
    )
    if response.status_code == 404:  # Nothing has been indexed yet.
        return []
    response.raise_for_status()
    return [point["payload"] for point in response.json()["result"]["points"]]


def format_chunk(chunk):
    page = f", pagina {chunk['page']}" if chunk["page"] else ""
    return f"[File: {chunk['path']}{page}]\n{chunk['text']}"


def format_sources(chunks):
    """List the consulted documents from the index data, never from the model's text."""
    lines = []
    for chunk in chunks:
        page = f", pagina {chunk['page']}" if chunk["page"] else ""
        line = f"- {chunk['path']}{page}"
        if line not in lines:
            lines.append(line)
    return "\n\n---\n**Documenti consultati** (dal più pertinente):\n" + "\n".join(lines)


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


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    payload = await request.json()
    cloud = payload.get("model") == CLOUD_MODEL

    sources = ""
    question = last_user_text(payload["messages"])
    if question and not question.startswith(WEBUI_TASK_PREFIX):
        try:
            chunks = await retrieve(question)
        except httpx.HTTPError as error:
            # Never answer without the archive while the user believes it was consulted.
            log.error("retrieval failed (%s)", type(error).__name__)
            return JSONResponse({"error": {"message": "Archivio non raggiungibile"}}, 502)
        log.info("retrieved %d chunks", len(chunks))
        if chunks:
            sources = format_sources(chunks)
            context = "\n\n".join(format_chunk(chunk) for chunk in chunks)
            payload["messages"] = [
                {"role": "system", "content": RAG_INSTRUCTIONS + context},
                *payload["messages"],
            ]

    restorer = None
    if cloud:
        try:
            messages, mapping = await anonymize(payload["messages"])
        except AnonymizationError as error:
            log.error("anonymization failed (%s): nothing sent to the cloud", error)
            message = "Anonimizzazione non riuscita: nulla è stato inviato al cloud"
            return JSONResponse({"error": {"message": message}}, 502)
        log.info("anonymized %d messages, %d values replaced", len(messages), len(mapping))
        restorer = Restorer(mapping)
        payload = {
            "model": "cloud",
            "messages": [{"role": "system", "content": CLOUD_INSTRUCTIONS}, *messages],
            "stream": bool(payload.get("stream")),
        }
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

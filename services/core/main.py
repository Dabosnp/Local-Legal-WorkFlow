import json
import logging
import os

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

OLLAMA_URL = os.environ["OLLAMA_URL"]
QDRANT_URL = os.environ["QDRANT_URL"]
LOCAL_MODEL = os.environ["LOCAL_MODEL"]
EMBEDDING_MODEL = os.environ["EMBEDDING_MODEL"]
THINK = os.environ["LOCAL_MODEL_THINK"] == "true"
RAG_TOP_K = 5
# Open WebUI sends its background jobs (titles, tags, follow-ups) as chat requests.
WEBUI_TASK_PREFIX = "### Task:"
RAG_INSTRUCTIONS = (
    "Sei l'assistente di uno studio legale. Di seguito trovi estratti dall'archivio dello studio. "
    "Se la domanda riguarda i documenti, rispondi usando solo questi estratti. Non citare i nomi "
    "dei file: le fonti vengono aggiunte automaticamente. Se la risposta non è negli estratti, "
    "rispondi esattamente: \"Non ho trovato questa informazione nell'archivio.\"\n\nESTRATTI:\n"
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("core")

app = FastAPI()
# No read timeout: on CPU a local model can take minutes to answer.
client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None))


def last_user_text(messages):
    for message in reversed(messages):
        if message.get("role") == "user":
            content = message.get("content")
            if isinstance(content, str):
                return content
            return " ".join(part.get("text", "") for part in content if part.get("type") == "text")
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


async def stream_with_sources(upstream, sources):
    """Relay the model's stream, adding the sources just before it finishes."""
    async for line in upstream.aiter_lines():
        if sources and line.startswith("data: ") and line != "data: [DONE]":
            data = json.loads(line[6:])
            if data["choices"] and data["choices"][0].get("finish_reason"):
                choice = {"index": 0, "delta": {"content": sources}, "finish_reason": None}
                yield f"data: {json.dumps({**data, 'choices': [choice]})}\n\n"
                sources = None
        yield line + "\n"


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/v1/models")
async def models():
    return {
        "object": "list",
        "data": [{"id": LOCAL_MODEL, "object": "model", "owned_by": "local"}],
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    payload = await request.json()
    payload["model"] = LOCAL_MODEL
    payload["reasoning_effort"] = "high" if THINK else "none"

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

    upstream_request = client.build_request(
        "POST", f"{OLLAMA_URL}/v1/chat/completions", json=payload
    )
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError:
        return JSONResponse({"error": {"message": "Ollama non raggiungibile"}}, 502)

    if sources and upstream.status_code == 200:
        if not payload.get("stream"):
            await upstream.aread()
            await upstream.aclose()
            data = upstream.json()
            data["choices"][0]["message"]["content"] += sources
            return JSONResponse(data)
        return StreamingResponse(
            stream_with_sources(upstream, sources),
            media_type=upstream.headers.get("content-type"),
            background=BackgroundTask(upstream.aclose),
        )

    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
        background=BackgroundTask(upstream.aclose),
    )

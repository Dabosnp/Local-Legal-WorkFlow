import os

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

OLLAMA_URL = os.environ["OLLAMA_URL"]
LOCAL_MODEL = os.environ["LOCAL_MODEL"]
THINK = os.environ["LOCAL_MODEL_THINK"] == "true"

app = FastAPI()
# No read timeout: on CPU a local model can take minutes to answer.
client = httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=None))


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

    upstream_request = client.build_request(
        "POST", f"{OLLAMA_URL}/v1/chat/completions", json=payload
    )
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError:
        return JSONResponse({"error": {"message": "Ollama non raggiungibile"}}, 502)

    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
        background=BackgroundTask(upstream.aclose),
    )

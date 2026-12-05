"""`studio-cloud-anonimizzato`: create a draft and answer with its preview. Never sends.

This module has no access to litellm (INV-1): the only code path that reaches the gateway is
the approval (`llw_core.cloud.approve`). Logs carry ids, counts and outcomes only.
"""

import logging
import time
from collections.abc import AsyncIterator

from fastapi.responses import JSONResponse, Response, StreamingResponse

from llw_core.auth import UserContext
from llw_core.chat import sse
from llw_core.chat.schemas import ChatCompletionRequest
from llw_core.cloud.drafts import DraftService
from llw_core.errors import CoreError
from llw_core.models_catalog import VirtualModel

_log = logging.getLogger("llw_core.chat")
MODEL = VirtualModel.STUDIO_CLOUD_ANONIMIZZATO.value


def last_user_text(req: ChatCompletionRequest) -> str:
    for message in reversed(req.messages):
        if message.role == "user":
            return message.text()
    return ""


async def _events(text: str) -> AsyncIterator[bytes]:
    cid, created = sse.new_id(), int(time.time())
    yield sse.format_event(sse.chunk(cid, created, MODEL, {"role": "assistant", "content": ""}))
    yield sse.format_event(sse.chunk(cid, created, MODEL, {"content": text}))
    yield sse.format_event(sse.chunk(cid, created, MODEL, {}, "stop"))
    yield sse.DONE


async def complete(req: ChatCompletionRequest, user: UserContext, drafts: DraftService) -> Response:
    start = time.perf_counter()
    try:
        created = await drafts.create(user, last_user_text(req))
    except CoreError as exc:
        _log.info(
            "chat_completion",
            extra={
                "user_id": user.user_id,
                "model": MODEL,
                "stream": req.stream,
                "outcome": "draft_blocked",
                "error_type": exc.code.value,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
            },
        )
        raise
    _log.info(
        "chat_completion",
        extra={
            "user_id": user.user_id,
            "model": MODEL,
            "stream": req.stream,
            "outcome": "draft_created",
            "draft_id": created.draft_id,
            "count": sum(created.counts.values()),
            "completion_chars": len(created.preview_markdown),
            "duration_ms": round((time.perf_counter() - start) * 1000, 2),
        },
    )
    if req.stream:
        return StreamingResponse(
            _events(created.preview_markdown),
            media_type="text/event-stream",
            headers=sse.SSE_HEADERS,
        )
    return JSONResponse(sse.completion(MODEL, created.preview_markdown, "stop", 0, 0))

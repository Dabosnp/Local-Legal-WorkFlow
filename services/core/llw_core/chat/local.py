"""`studio-locale`: forward the chat to Ollama (/api/chat), streaming or not.

Logs carry only ids, counts, durations and outcomes (INV-5).
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing

from fastapi.responses import JSONResponse, Response, StreamingResponse

from llw_core.auth import UserContext
from llw_core.chat import sse
from llw_core.chat.prompt import SYSTEM_PROMPT
from llw_core.chat.schemas import ChatCompletionRequest
from llw_core.errors import CATALOG, CoreError
from llw_core.llm.ollama import OllamaChunk, OllamaClient, build_options
from llw_core.models_catalog import VirtualModel
from llw_core.settings import Settings

_log = logging.getLogger("llw_core.chat")
MODEL = VirtualModel.STUDIO_LOCALE.value


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def _log_chat(
    user: UserContext,
    req: ChatCompletionRequest,
    outcome: str,
    start: float,
    *,
    prompt_chars: int,
    completion_chars: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    error_type: str | None = None,
    ttft_ms: float | None = None,
) -> None:
    _log.info(
        "chat_completion",
        extra={
            "user_id": user.user_id,
            "model": MODEL,
            "stream": req.stream,
            "outcome": outcome,
            "error_type": error_type,
            "count": len(req.messages),
            "prompt_chars": prompt_chars,
            "completion_chars": completion_chars,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "duration_ms": _ms(start),
            "ttft_ms": ttft_ms,
        },
    )


async def complete(
    req: ChatCompletionRequest, user: UserContext, ollama: OllamaClient, settings: Settings
) -> Response:
    start = time.perf_counter()
    client_messages = [{"role": m.role, "content": m.text()} for m in req.messages]
    prompt_chars = sum(len(m["content"]) for m in client_messages)
    # The fixed system prompt always comes first; the client's system messages follow it.
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *client_messages]
    options = build_options(
        temperature=req.temperature,
        top_p=req.top_p,
        max_tokens=req.max_tokens,
        stop=req.stop,
        seed=req.seed,
    )
    think = settings.ollama_think

    if not req.stream:
        try:
            result = await ollama.chat(settings.local_model, messages, options, think)
        except CoreError as exc:
            _log_chat(
                user, req, "error", start, prompt_chars=prompt_chars, error_type=exc.code.value
            )
            raise
        _log_chat(
            user,
            req,
            "ok",
            start,
            prompt_chars=prompt_chars,
            completion_chars=len(result.content),
            prompt_tokens=result.prompt_eval_count,
            completion_tokens=result.eval_count,
        )
        return JSONResponse(
            sse.completion(
                MODEL,
                result.content,
                sse.map_finish_reason(result.done_reason),
                result.prompt_eval_count,
                result.eval_count,
            )
        )

    gen = ollama.chat_stream(settings.local_model, messages, options, think)
    # Wait for the first element before answering: connection/status errors still become
    # a regular JSON error response instead of a broken stream.
    try:
        first = await anext(gen, None)
    except CoreError as exc:
        _log_chat(user, req, "error", start, prompt_chars=prompt_chars, error_type=exc.code.value)
        raise
    except BaseException:
        await gen.aclose()
        raise
    ttft = _ms(start)
    return StreamingResponse(
        _stream(req, user, gen, first, start, ttft, prompt_chars),
        media_type="text/event-stream",
        headers=sse.SSE_HEADERS,
    )


async def _stream(
    req: ChatCompletionRequest,
    user: UserContext,
    gen: AsyncGenerator[OllamaChunk],
    first: OllamaChunk | None,
    start: float,
    ttft: float,
    prompt_chars: int,
) -> AsyncIterator[bytes]:
    cid, created = sse.new_id(), int(time.time())
    outcome, error_type = "ok", None
    chars = prompt_tokens = completion_tokens = 0
    finish = "stop"
    try:
        yield sse.format_event(sse.chunk(cid, created, MODEL, {"role": "assistant", "content": ""}))
        try:
            async with aclosing(gen):
                current = first
                while current is not None:
                    if current.content:
                        chars += len(current.content)
                        yield sse.format_event(
                            sse.chunk(cid, created, MODEL, {"content": current.content})
                        )
                    if current.done:
                        finish = sse.map_finish_reason(current.done_reason)
                        prompt_tokens = current.prompt_eval_count
                        completion_tokens = current.eval_count
                        break
                    current = await anext(gen, None)
        except CoreError as exc:
            outcome, error_type = "error", exc.code.value
            spec = CATALOG[exc.code]
            yield sse.format_event(
                {"error": {"message": spec.message, "type": spec.type, "code": exc.code.value}}
            )
            yield sse.DONE
            return
        yield sse.format_event(sse.chunk(cid, created, MODEL, {}, finish))
        if req.include_usage():
            yield sse.format_event(
                sse.usage_chunk(cid, created, MODEL, prompt_tokens, completion_tokens)
            )
        yield sse.DONE
    except (GeneratorExit, asyncio.CancelledError):
        outcome = "client_disconnected"
        raise
    except Exception as exc:
        outcome, error_type = "error", type(exc).__name__
        raise
    finally:
        _log_chat(
            user,
            req,
            outcome,
            start,
            prompt_chars=prompt_chars,
            completion_chars=chars,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            error_type=error_type,
            ttft_ms=ttft,
        )

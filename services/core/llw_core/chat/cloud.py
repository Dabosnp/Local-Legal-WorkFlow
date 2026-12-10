"""Cloud models: create a draft and answer with its preview. Never sends.

`studio-cloud-anonimizzato` has no archive; `archivio-cloud-anonimizzato` (plan 009, D10) adds the
passages of the local archive, which go through the same draft, preview and approval (INV-11).
This module has no access to litellm (INV-1): the only code path that reaches the gateway is
the approval (`llw_core.cloud.approve`). Logs carry ids, counts and outcomes only.
"""

import logging
import time
from collections.abc import AsyncIterator

from fastapi.responses import JSONResponse, Response, StreamingResponse

from llw_core.auth import UserContext
from llw_core.chat import sse
from llw_core.chat.archive import error_code_for
from llw_core.chat.schemas import ChatCompletionRequest
from llw_core.cloud.archive_context import ArchiveContext, ArchiveContextProvider
from llw_core.cloud.drafts import ARCHIVE_QUESTION_MAX_CHARS, CreatedDraft, DraftService
from llw_core.errors import CoreError, ErrorCode
from llw_core.models_catalog import VirtualModel
from llw_core.rag.errors import RetrievalError

_log = logging.getLogger("llw_core.chat")
MODEL = VirtualModel.STUDIO_CLOUD_ANONIMIZZATO.value
ARCHIVE_MODEL = VirtualModel.ARCHIVIO_CLOUD_ANONIMIZZATO.value
NOT_FOUND_TEXT = (
    "Nell'archivio non ho trovato nulla di pertinente a questa domanda: nessun dato è stato "
    "preparato per l'invio al cloud."
)


def last_user_text(req: ChatCompletionRequest) -> str:
    for message in reversed(req.messages):
        if message.role == "user":
            return message.text()
    return ""


async def _events(model: str, text: str) -> AsyncIterator[bytes]:
    cid, created = sse.new_id(), int(time.time())
    yield sse.format_event(sse.chunk(cid, created, model, {"role": "assistant", "content": ""}))
    yield sse.format_event(sse.chunk(cid, created, model, {"content": text}))
    yield sse.format_event(sse.chunk(cid, created, model, {}, "stop"))
    yield sse.DONE


def _respond(model: str, text: str, stream: bool) -> Response:
    if stream:
        return StreamingResponse(
            _events(model, text), media_type="text/event-stream", headers=sse.SSE_HEADERS
        )
    return JSONResponse(sse.completion(model, text, "stop", 0, 0))


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


async def complete(
    req: ChatCompletionRequest,
    user: UserContext,
    drafts: DraftService,
    archive: ArchiveContextProvider | None = None,
) -> Response:
    start = time.perf_counter()
    model = MODEL if archive is None else ARCHIVE_MODEL
    context: ArchiveContext | None = None
    try:
        if archive is not None:
            question = last_user_text(req)
            if len(question) > ARCHIVE_QUESTION_MAX_CHARS:  # before any scan or retrieval
                raise CoreError(ErrorCode.ANON_TEXT_TOO_LARGE)
            context = await archive.fetch(user, question, req.messages)
            early = _early_answer(context)
            if early is not None:
                _log.info(
                    "chat_completion",
                    extra={
                        "user_id": user.user_id, "model": model, "stream": req.stream,
                        "outcome": context.outcome, "retrieval_ms": context.retrieval_ms,
                        "filters": context.filters, "duration_ms": _ms(start),
                        "practice": context.practice,
                        "practice_candidates": context.practice_candidates,
                        "relevance_path": context.relevance_path,
                    },
                )  # fmt: skip
                return _respond(model, early, req.stream)
            created = await drafts.create(user, context.question, context)
        else:
            created = await drafts.create(user, last_user_text(req))
    except RetrievalError as exc:
        # No retrieval, no draft, nothing leaves (D13): the same explicit errors as the local chat.
        code = error_code_for(exc)
        _log.info(
            "chat_completion",
            extra={
                "user_id": user.user_id, "model": model, "stream": req.stream,
                "outcome": "retrieval_failed", "error_type": code.value, "duration_ms": _ms(start),
            },
        )  # fmt: skip
        raise CoreError(code) from None
    except CoreError as exc:
        _log.info(
            "chat_completion",
            extra={
                "user_id": user.user_id,
                "model": model,
                "stream": req.stream,
                "outcome": "draft_blocked",
                "error_type": exc.code.value,
                "duration_ms": _ms(start),
            },
        )
        raise
    _log_created(req, user, model, created, context, start)
    text = created.preview_markdown
    if context is not None and context.warnings:
        warnings = "".join(f"{w}\n\n" for w in context.warnings)
        # The practice header stays the first line of the answer (D9), then the warnings.
        if context.practice_header and text.startswith(context.practice_header + "\n\n"):
            head = context.practice_header + "\n\n"
            text = head + warnings + text[len(head) :]
        else:
            text = warnings + text
    return _respond(model, text, req.stream)


def _early_answer(context: ArchiveContext) -> str | None:
    """Local answers that make no draft: nothing is anonymized and nothing leaves (INV-1)."""
    if context.outcome == "not_found":
        return context.early_text + NOT_FOUND_TEXT
    if context.outcome in ("empty_question", "choice", "blocked", "not_allowed"):
        return context.early_text
    return None


def _log_created(
    req: ChatCompletionRequest,
    user: UserContext,
    model: str,
    created: CreatedDraft,
    context: ArchiveContext | None,
    start: float,
) -> None:
    extra: dict[str, object] = {
        "user_id": user.user_id,
        "model": model,
        "stream": req.stream,
        "outcome": "draft_created",
        "draft_id": created.draft_id,
        "count": sum(created.counts.values()),
        "completion_chars": len(created.preview_markdown),
        "duration_ms": _ms(start),
    }
    if context is not None:
        extra["retrieval_ms"] = context.retrieval_ms
        extra["filters"] = context.filters
        extra["practice"] = context.practice
        extra["practice_candidates"] = context.practice_candidates
        extra["relevance_path"] = context.relevance_path
    _log.info("chat_completion", extra=extra)

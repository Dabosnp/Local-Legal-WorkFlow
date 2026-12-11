"""`archivio-locale`: answers from the archive with verified citations (plan 009, step 11).

The last user message is the question (D5): filters are read from it (F-47), the practice is
recognised from the folder names or read back from the conversation (plan 010, ADR 014), the
retriever runs (INV-8), below the threshold the answer is fixed and the model is never called
(F-46), otherwise the local model receives the fixed prompt, the labelled passages and the
question. Every answer starts with the header line of the practice in use (D9); it is local text
and never reaches the model. Several practices matching means a numbered list and no model call.
Citations are verified while streaming (INV-9). Logs carry counts, durations and outcomes only
(INV-5, D24): never a folder name, the question or the header.
"""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any

from fastapi.responses import JSONResponse, Response, StreamingResponse

from llw_core.auth import UserContext
from llw_core.chat import sse
from llw_core.chat.schemas import ChatCompletionRequest
from llw_core.errors import CATALOG, CoreError, ErrorCode
from llw_core.llm.ollama import OllamaChunk, OllamaClient, build_options
from llw_core.models_catalog import VirtualModel
from llw_core.rag.archive_prompt import (
    ARCHIVE_SYSTEM_PROMPT,
    QUESTION_REMINDER,
    build_context_message,
)
from llw_core.rag.citations import CitationFilter, SourceRef
from llw_core.rag.errors import (
    EmbedModelNotReadyError,
    IndexNotReadyError,
    IndexUnavailableError,
    RetrievalError,
    RetrievalUnavailableError,
)
from llw_core.rag.practice_state import choice_message, practice_header, resolve
from llw_core.rag.query_filters import EMPTY_QUESTION_MESSAGE, parse_question
from llw_core.rag.retrieve import RetrievalScope, RetrievedPassage
from llw_core.rag.service import RetrievalProvider
from llw_core.settings import Settings

_log = logging.getLogger("llw_core.chat")
MODEL = VirtualModel.ARCHIVIO_LOCALE.value
NOT_FOUND_TEXT = "Nell'archivio non ho trovato nulla di pertinente a questa domanda."
EMPTY_PRACTICE_TEXT = "Nella pratica indicata non ci sono documenti indicizzati."


@dataclass
class Run:
    """What is known about one request, for the streaming body and the log (counts only)."""

    prefix: str
    passages: list[RetrievedPassage]
    retrieval_ms: int
    filters: int
    prompt_chars: int
    practice: str = "none"
    practice_candidates: int = 0
    relevance_path: str = "none"

    def seen(self) -> dict[str, Any]:
        return {
            "practice": self.practice,
            "practice_candidates": self.practice_candidates,
            "relevance_path": self.relevance_path,
        }

    def new_filter(self) -> CitationFilter:
        return CitationFilter({p.label: SourceRef.from_passage(p) for p in self.passages})


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def error_code_for(exc: RetrievalError) -> ErrorCode:
    if isinstance(exc, IndexUnavailableError):
        return ErrorCode.RAG_INDEX_MISSING
    if isinstance(exc, IndexNotReadyError):
        return ErrorCode.RAG_INDEX_BUSY
    if isinstance(exc, EmbedModelNotReadyError):
        return ErrorCode.RAG_EMBED_NOT_READY
    if isinstance(exc, RetrievalUnavailableError):
        return ErrorCode.LOCAL_MODEL_UNAVAILABLE
    return ErrorCode.RAG_SEARCH_FAILED


def _log_chat(
    user: UserContext,
    req: ChatCompletionRequest,
    outcome: str,
    start: float,
    *,
    count: int = 0,
    retrieval_ms: int | None = None,
    filters: int = 0,
    prompt_chars: int = 0,
    completion_chars: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    citations_valid: int | None = None,
    citations_removed: int | None = None,
    citations_removed_numeric: int | None = None,
    citations_removed_unknown: int | None = None,
    citations_bare: int | None = None,
    error_type: str | None = None,
    ttft_ms: float | None = None,
    practice: str | None = None,
    practice_candidates: int | None = None,
    relevance_path: str | None = None,
) -> None:
    _log.info(
        "chat_completion",
        extra={
            "user_id": user.user_id,
            "model": MODEL,
            "stream": req.stream,
            "outcome": outcome,
            "error_type": error_type,
            "count": count,
            "retrieval_ms": retrieval_ms,
            "filters": filters,
            "citations_valid": citations_valid,
            "citations_removed": citations_removed,
            "citations_removed_numeric": citations_removed_numeric,
            "citations_removed_unknown": citations_removed_unknown,
            "citations_bare": citations_bare,
            "prompt_chars": prompt_chars,
            "completion_chars": completion_chars,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "duration_ms": _ms(start),
            "ttft_ms": ttft_ms,
            "practice": practice,
            "practice_candidates": practice_candidates,
            "relevance_path": relevance_path,
        },
    )


def _last_user_text(req: ChatCompletionRequest) -> str:
    for message in reversed(req.messages):
        if message.role == "user":
            return message.text()
    return ""


async def _fixed_events(text: str) -> AsyncIterator[bytes]:
    cid, created = sse.new_id(), int(time.time())
    yield sse.format_event(sse.chunk(cid, created, MODEL, {"role": "assistant", "content": ""}))
    yield sse.format_event(sse.chunk(cid, created, MODEL, {"content": text}))
    yield sse.format_event(sse.chunk(cid, created, MODEL, {}, "stop"))
    yield sse.DONE


def _fixed(text: str, stream: bool) -> Response:
    if stream:
        return StreamingResponse(
            _fixed_events(text), media_type="text/event-stream", headers=sse.SSE_HEADERS
        )
    return JSONResponse(sse.completion(MODEL, text, "stop", 0, 0))


async def complete(
    req: ChatCompletionRequest,
    user: UserContext,
    ollama: OllamaClient,
    settings: Settings,
    retrieval: RetrievalProvider,
) -> Response:
    start = time.perf_counter()
    parsed = parse_question(_last_user_text(req))
    n_filters = len(parsed.filters)
    try:
        context = await retrieval.practice_context()
    except RetrievalError as exc:
        code = error_code_for(exc)
        _log_chat(user, req, "error", start, filters=n_filters, error_type=code.value)
        raise CoreError(code) from None
    resolution = resolve(req.messages, parsed, context.matcher)
    notes = "".join(f"{w}\n\n" for w in (*parsed.warnings, *resolution.warnings))
    seen: dict[str, Any] = {
        "practice": resolution.source,
        "practice_candidates": resolution.candidate_count,
    }
    if resolution.source in ("ambiguous", "too_many"):
        _log_chat(user, req, "practice_choice", start, filters=n_filters, **seen)
        return _fixed(choice_message(resolution.candidates) + "\n\n" + notes.rstrip(), req.stream)
    header = practice_header(resolution.node)
    warnings = header + notes
    if not parsed.question:
        _log_chat(user, req, "empty_question", start, filters=n_filters, **seen)
        return _fixed(warnings + EMPTY_QUESTION_MESSAGE, req.stream)
    scope = RetrievalScope(
        rel_prefix=resolution.node.path if resolution.node else None,
        practice_terms=resolution.terms,
        established=resolution.node is not None,
        file_matcher=context.files,
    )
    try:
        result = await retrieval.retrieve(user, parsed.question, parsed.filters, scope)
    except RetrievalError as exc:
        code = error_code_for(exc)
        _log_chat(user, req, "error", start, filters=n_filters, error_type=code.value, **seen)
        raise CoreError(code) from None
    if result.outcome != "ok" or not result.passages:
        _log_chat(
            user, req, "not_found", start, retrieval_ms=result.retrieval_ms, filters=n_filters,
            relevance_path=result.relevance_path, **seen,
        )  # fmt: skip
        text = EMPTY_PRACTICE_TEXT if result.reason == "empty_practice" else NOT_FOUND_TEXT
        return _fixed(warnings + text, req.stream)

    messages = [
        {"role": "system", "content": ARCHIVE_SYSTEM_PROMPT},
        {"role": "system", "content": build_context_message(result.passages)},
        {"role": "user", "content": parsed.question + QUESTION_REMINDER},
    ]
    run = Run(
        prefix=warnings,
        passages=result.passages,
        retrieval_ms=result.retrieval_ms,
        filters=n_filters,
        prompt_chars=sum(len(m["content"]) for m in messages),
        practice=resolution.source,
        practice_candidates=resolution.candidate_count,
        relevance_path=result.relevance_path,
    )
    options = build_options(
        temperature=req.temperature, top_p=req.top_p, max_tokens=req.max_tokens, stop=req.stop,
        seed=req.seed,
    )  # fmt: skip
    think = settings.ollama_think

    def log_failure(exc: CoreError) -> None:
        _log_chat(
            user, req, "error", start, count=len(run.passages), retrieval_ms=run.retrieval_ms,
            filters=n_filters, prompt_chars=run.prompt_chars, error_type=exc.code.value,
            **run.seen(),
        )  # fmt: skip

    if not req.stream:
        try:
            answer = await ollama.chat(settings.local_model, messages, options, think)
        except CoreError as exc:
            log_failure(exc)
            raise
        verified = run.new_filter()
        text = run.prefix + verified.feed(answer.content) + verified.finish()
        _log_chat(
            user, req, "ok", start, count=len(run.passages), retrieval_ms=run.retrieval_ms,
            filters=n_filters, prompt_chars=run.prompt_chars, completion_chars=len(text),
            prompt_tokens=answer.prompt_eval_count, completion_tokens=answer.eval_count,
            citations_valid=verified.valid, citations_removed=verified.removed,
            citations_removed_numeric=verified.removed_numeric,
            citations_removed_unknown=verified.removed_unknown_label,
            citations_bare=verified.bare_labels, **run.seen(),
        )  # fmt: skip
        return JSONResponse(
            sse.completion(
                MODEL,
                text,
                sse.map_finish_reason(answer.done_reason),
                answer.prompt_eval_count,
                answer.eval_count,
            )  # fmt: skip
        )

    gen = ollama.chat_stream(settings.local_model, messages, options, think)
    # Same as the local chat: wait for the first element so connection and status errors are a
    # regular JSON error and not a broken stream.
    try:
        first = await anext(gen, None)
    except CoreError as exc:
        log_failure(exc)
        raise
    except BaseException:
        await gen.aclose()
        raise
    return StreamingResponse(
        _stream(req, user, gen, first, start, _ms(start), run),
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
    run: Run,
) -> AsyncIterator[bytes]:
    cid, created = sse.new_id(), int(time.time())
    outcome, error_type = "ok", None
    chars = prompt_tokens = completion_tokens = 0
    finish = "stop"
    verified = run.new_filter()

    def content(text: str) -> bytes:
        return sse.format_event(sse.chunk(cid, created, MODEL, {"content": text}))

    try:
        yield sse.format_event(sse.chunk(cid, created, MODEL, {"role": "assistant", "content": ""}))
        try:
            async with aclosing(gen):
                if run.prefix:
                    chars += len(run.prefix)
                    yield content(run.prefix)
                current = first
                while current is not None:
                    if current.content:
                        safe = verified.feed(current.content)
                        if safe:
                            chars += len(safe)
                            yield content(safe)
                    if current.done:
                        finish = sse.map_finish_reason(current.done_reason)
                        prompt_tokens = current.prompt_eval_count
                        completion_tokens = current.eval_count
                        break
                    current = await anext(gen, None)
            tail = verified.finish()
            if tail:
                chars += len(tail)
                yield content(tail)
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
            user, req, outcome, start, count=len(run.passages), retrieval_ms=run.retrieval_ms,
            filters=run.filters, prompt_chars=run.prompt_chars, completion_chars=chars,
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            citations_valid=verified.valid, citations_removed=verified.removed,
            citations_removed_numeric=verified.removed_numeric,
            citations_removed_unknown=verified.removed_unknown_label,
            citations_bare=verified.bare_labels,
            error_type=error_type, ttft_ms=ttft, **run.seen(),
        )  # fmt: skip

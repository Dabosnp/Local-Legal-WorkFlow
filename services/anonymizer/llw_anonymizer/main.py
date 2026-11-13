"""FastAPI application of the anonymizer (TRD 2.2, plan 006 step 11).

POST /analyze answers 200 only when, in the same request, the NER model is loaded and answered,
the rules answered, union and pseudonymization succeeded and the final anti-leak check passed.
Every other outcome is an explicit error with a fixed body (fail-closed, INV-1, F-17):
413 text_too_large, 503 model_unavailable or busy, 504 timeout, 500 analysis_failed.
There is no rules-only path and no switch. GET /health is the readiness: 200 only with the model
ready (D10). ``torch`` is never imported here: the backend is loaded with ``importlib`` (R11).
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import re
import threading
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from llw_anonymizer import pipeline
from llw_anonymizer.logging_json import configure_logging
from llw_anonymizer.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    DetectedEntity,
    ErrorResponse,
)
from llw_anonymizer.ner import NerBackend
from llw_anonymizer.settings import Settings

_log = logging.getLogger("llw_anonymizer")
_MIN_LEAK_CHARS = 4

BackendLoader = Callable[[Settings], NerBackend]


def _default_loader(settings: Settings) -> NerBackend:
    module: Any = importlib.import_module("llw_anonymizer.ner.hf_backend")
    backend: NerBackend = module.load(settings.model_dir, settings.num_threads)
    return backend


@dataclass
class _ModelState:
    status: str = "loading"  # loading -> ready | failed
    backend: NerBackend | None = None


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content=ErrorResponse(error=code).model_dump())


def _leaks(text: str, result: pipeline.AnalysisResult) -> bool:
    """Final anti-leak check: spans consistent, no mapped value left in the output text."""
    previous_end = 0
    for span in result.spans:
        if not 0 <= span.start < span.end <= len(text) or span.start < previous_end:
            return True
        previous_end = span.end
    output = result.pseudonymized_text.casefold()
    for entry in result.mapping:
        value = " ".join(entry.value.casefold().split())
        if len(value) < _MIN_LEAK_CHARS:
            continue
        body = r"\s+".join(re.escape(w) for w in value.split())
        if re.search(rf"(?<!\w){body}(?!\w)", output):
            return True
    return False


def create_app(
    settings: Settings | None = None,
    backend_loader: BackendLoader | None = None,
    load_in_background: bool = True,
) -> FastAPI:
    configure_logging()
    config = settings or Settings.from_env()
    loader = backend_loader or _default_loader
    state = _ModelState()
    # A thread semaphore: independent of the event loop, released from the worker thread.
    slots = threading.BoundedSemaphore(config.concurrency)
    executor = ThreadPoolExecutor(max_workers=config.concurrency, thread_name_prefix="llw-analyze")

    def load_model() -> None:
        started = time.perf_counter()
        try:
            backend = loader(config)
        except Exception as exc:
            state.status = "failed"
            _log.error(
                "model_load_failed",
                extra={
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "error_type": type(exc).__name__,
                },
            )
            return
        state.backend = backend
        state.status = "ready"
        _log.info(
            "model_loaded",
            extra={"duration_ms": round((time.perf_counter() - started) * 1000, 2)},
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if load_in_background:
            threading.Thread(target=load_model, name="llw-model-load", daemon=True).start()
        else:
            load_model()
        yield

    app = FastAPI(
        title="llw-anonymizer", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )

    @app.middleware("http")
    async def request_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
        except Exception as exc:
            _log.error(
                "request_failed",
                extra={"request_id": request_id, "error_type": type(exc).__name__},
            )
            response = JSONResponse(status_code=500, content={"error": "internal_error"})
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        _log.info(
            "request",
            extra={
                "request_id": request_id,
                "status_code": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                "check": getattr(route, "path", "unmatched"),
            },
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        detail = [{"loc": e["loc"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    @app.exception_handler(Exception)
    async def generic_handler(_: Request, __: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"error": "internal_error"})

    @app.get("/health")
    async def health() -> JSONResponse:
        if state.status == "ready":
            return JSONResponse(status_code=200, content={"status": "ok"})
        code = "starting" if state.status == "loading" else "unavailable"
        return JSONResponse(status_code=503, content={"status": code})

    def failed(request_id: str, status: int, code: str, error_type: str = "") -> JSONResponse:
        extra: dict[str, Any] = {"request_id": request_id, "outcome": code}
        if error_type:
            extra["error_type"] = error_type
        _log.warning("analyze_failed", extra=extra)
        return _error(status, code)

    @app.post(
        "/analyze",
        response_model=AnalyzeResponse,
        responses={
            413: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
            504: {"model": ErrorResponse},
        },
    )
    async def analyze(body: AnalyzeRequest, request: Request) -> JSONResponse:
        request_id: str = request.state.request_id
        started = time.perf_counter()
        if len(body.text) > config.max_chars:
            return failed(request_id, 413, "text_too_large")
        backend = state.backend
        if state.status != "ready" or backend is None:
            return failed(request_id, 503, "model_unavailable")
        if not await asyncio.to_thread(slots.acquire, True, config.analyze_timeout_s):
            return failed(request_id, 503, "busy")
        loop = asyncio.get_running_loop()
        try:
            future = loop.run_in_executor(
                executor, pipeline.analyze, body.text, body.known_entities, backend
            )
        except Exception as exc:
            slots.release()
            return failed(request_id, 500, "analysis_failed", type(exc).__name__)
        # The slot is released when the thread really ends, even after a timeout (R10).
        future.add_done_callback(lambda _: slots.release())
        try:
            result = await asyncio.wait_for(
                asyncio.shield(future), timeout=config.analyze_timeout_s
            )
        except TimeoutError:
            return failed(request_id, 504, "timeout")
        except Exception as exc:
            return failed(request_id, 500, "analysis_failed", type(exc).__name__)
        if _leaks(body.text, result):
            return failed(request_id, 500, "analysis_failed", "LeakCheckFailed")
        counts = Counter(span.type.value for span in result.spans)
        _log.info(
            "analyze_done",
            extra={
                "request_id": request_id,
                "outcome": "ok",
                "count": len(body.text),
                "counts": dict(sorted(counts.items())),
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "model_ms": result.model_ms,
            },
        )
        response = AnalyzeResponse(
            entities=[
                DetectedEntity(
                    type=s.type.value, start=s.start, end=s.end, score=s.score, source=s.source
                )
                for s in result.spans
            ],
            pseudonymized_text=result.pseudonymized_text,
            proposed_mapping=list(result.mapping),
        )
        return JSONResponse(status_code=200, content=response.model_dump())

    return app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)

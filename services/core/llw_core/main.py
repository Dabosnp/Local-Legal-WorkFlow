"""FastAPI application factory for the core service (skeleton)."""

import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from llw_core.api import admin as admin_api
from llw_core.api import drafts as drafts_api
from llw_core.api import openai_compat
from llw_core.api import rag as rag_api
from llw_core.audit.chain import AuditLog
from llw_core.auth import key_digest
from llw_core.cloud.allowlist import CloudAllowlist
from llw_core.cloud.anonymizer_client import AnonymizerClient
from llw_core.cloud.approve import make_approver
from llw_core.cloud.archive_context import ArchiveContextProvider
from llw_core.cloud.context import ContextProvider, EmptyContextProvider
from llw_core.cloud.drafts import DraftService
from llw_core.cloud.preview import render as render_preview
from llw_core.cloud.store import Store
from llw_core.errors import CoreError, ErrorCode, error_response
from llw_core.health import ClientFactory, default_client, router
from llw_core.llm.ollama import OllamaClient
from llw_core.logging_json import configure_logging
from llw_core.rag.service import LazyRetrieval, RetrievalProvider
from llw_core.rag.settings import RagSettings
from llw_core.rag.supervisor import WorkerSupervisor
from llw_core.settings import Settings, load_settings
from storage.db import open_db
from storage.field_cipher import FieldCipher, load_key

_log = logging.getLogger("llw_core")


def create_app(
    settings: Settings | None = None,
    client_factory: ClientFactory = default_client,
    context_provider: ContextProvider | None = None,
    start_rag_worker: bool = True,
    rag_supervisor: WorkerSupervisor | None = None,
    rag_settings: RagSettings | None = None,
    retrieval: RetrievalProvider | None = None,
) -> FastAPI:
    configure_logging()
    resolved = settings if settings is not None else load_settings()
    # One Ollama client for the whole app, built by the same factory used by /ready, so tests
    # that inject a transport see every outgoing call.
    ollama = OllamaClient(
        client_factory(
            httpx.Timeout(
                connect=resolved.ollama_connect_timeout_s,
                read=resolved.ollama_read_timeout_s,
                write=10.0,
                pool=5.0,
            )
        ),
        resolved.ollama_url,
    )

    cipher = FieldCipher(load_key(resolved.audit_db_key_file))
    db = open_db(resolved.core_db_path)
    store = Store(db, cipher)
    anonymizer = AnonymizerClient(
        client_factory(httpx.Timeout(resolved.anon_timeout_s, connect=5.0)),
        resolved.anonymizer_url,
    )
    drafts = DraftService(
        store,
        anonymizer,
        context_provider if context_provider is not None else EmptyContextProvider(),
        resolved,
        render_preview,
    )

    # Plan 009: the retriever for `archivio-locale` opens the index at the first question, so the
    # API starts (and the local chat works) even when nothing is indexed yet.
    lazy_retrieval = LazyRetrieval(rag_settings, client_factory)
    archive_retrieval: RetrievalProvider = retrieval if retrieval is not None else lazy_retrieval

    audit = AuditLog(cipher)
    approver, close_gateway = make_approver(
        store,
        audit,
        drafts,
        client_factory(httpx.Timeout(resolved.cloud_timeout_s, connect=5.0)),
        resolved,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Plan 008, D3/D19: the ingestion worker is a supervised child; its death never
        # changes /health or /ready. Switched off only by this parameter (tests), not by env.
        supervisor = (rag_supervisor or WorkerSupervisor()) if start_rag_worker else None
        if supervisor is not None:
            supervisor.start()
        yield
        if supervisor is not None:
            supervisor.stop()
        await ollama.aclose()
        await lazy_retrieval.aclose()
        await anonymizer.aclose()
        await close_gateway()
        db.close()

    app = FastAPI(
        title="llw-core", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.settings = resolved
    app.state.ollama = ollama
    app.state.client_factory = client_factory
    app.state.store = store
    app.state.audit = audit
    app.state.approver = approver
    app.state.drafts = drafts
    app.state.rag_settings = rag_settings  # None: loaded lazily by the /rag routes
    app.state.retrieval = archive_retrieval
    app.state.archive_context = ArchiveContextProvider(
        archive_retrieval, CloudAllowlist(resolved.cloud_archive_allowlist_file)
    )
    # Only the digest is kept: the plaintext key is not stored in app.state.
    app.state.internal_key_digest = key_digest(
        app.state.settings.core_internal_key.get_secret_value()
    )

    @app.middleware("http")
    async def request_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = str(uuid.uuid4())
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
            response = error_response(ErrorCode.INTERNAL_ERROR)
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        template = getattr(route, "path", "unmatched")
        user_id = getattr(request.state, "user_id", None)
        _log.info(
            "request",
            extra={
                "user_id": user_id,
                "request_id": request_id,
                "status_code": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                "check": template,
            },
        )
        return response

    @app.exception_handler(CoreError)
    async def core_error_handler(_: Request, exc: CoreError) -> JSONResponse:
        _log.info("request_error", extra={"error_type": exc.code.value})
        return error_response(exc.code)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, __: RequestValidationError) -> JSONResponse:
        # No `detail`, no `input`: the body never echoes what the client sent (INV-5).
        _log.info("request_error", extra={"error_type": ErrorCode.INVALID_REQUEST.value})
        return error_response(ErrorCode.INVALID_REQUEST)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: ErrorCode.NOT_FOUND, 405: ErrorCode.METHOD_NOT_ALLOWED}.get(
            exc.status_code, ErrorCode.INTERNAL_ERROR
        )
        _log.info("request_error", extra={"error_type": code.value})
        return error_response(code, exc.status_code)

    @app.exception_handler(Exception)
    async def generic_handler(_: Request, exc: Exception) -> JSONResponse:
        _log.error("request_error", extra={"error_type": type(exc).__name__})
        return error_response(ErrorCode.INTERNAL_ERROR)

    app.include_router(router)
    app.include_router(openai_compat.router)
    app.include_router(drafts_api.router)
    app.include_router(admin_api.router)
    app.include_router(rag_api.router)
    return app


def __getattr__(name: str) -> FastAPI:
    # Lazy `app` for uvicorn (`llw_core.main:app`): settings are loaded only when served.
    if name == "app":
        return create_app()
    raise AttributeError(name)

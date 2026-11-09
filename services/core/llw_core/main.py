"""FastAPI application factory for the core service (skeleton)."""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from llw_core.health import ClientFactory, default_client, router
from llw_core.logging_json import configure_logging
from llw_core.settings import Settings, load_settings

_log = logging.getLogger("llw_core")


def create_app(
    settings: Settings | None = None, client_factory: ClientFactory = default_client
) -> FastAPI:
    configure_logging()
    app = FastAPI(title="llw-core", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings if settings is not None else load_settings()
    app.state.client_factory = client_factory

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
            response = JSONResponse(status_code=500, content={"error": "internal_error"})
        response.headers["X-Request-ID"] = request_id
        route = request.scope.get("route")
        template = getattr(route, "path", "unmatched")
        _log.info(
            "request",
            extra={
                "request_id": request_id,
                "status_code": status,
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                "check": template,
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

    app.include_router(router)
    return app


def __getattr__(name: str) -> FastAPI:
    # Lazy `app` for uvicorn (`llw_core.main:app`): settings are loaded only when served.
    if name == "app":
        return create_app()
    raise AttributeError(name)

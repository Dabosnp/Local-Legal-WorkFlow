"""FastAPI application factory for the anonymizer (skeleton).

POST /analyze answers 501: an explicit error is treated as a block by the caller (fail-closed),
while a 200 with no entities would be indistinguishable from "nothing found" (TRD 2.2).
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from llw_anonymizer.logging_json import configure_logging
from llw_anonymizer.models import AnalyzeRequest, AnalyzeResponse, ErrorResponse

_log = logging.getLogger("llw_anonymizer")


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="llw-anonymizer", docs_url=None, redoc_url=None, openapi_url=None)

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
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/analyze",
        response_model=AnalyzeResponse,
        responses={501: {"model": ErrorResponse}},
    )
    async def analyze(body: AnalyzeRequest, request: Request) -> JSONResponse:
        _log.info(
            "analyze_rejected",
            extra={
                "request_id": request.state.request_id,
                "outcome": "not_implemented",
                "count": len(body.text),
            },
        )
        return JSONResponse(
            status_code=501, content=ErrorResponse(error="not_implemented", stub=True).model_dump()
        )

    return app


def __getattr__(name: str) -> FastAPI:
    if name == "app":
        return create_app()
    raise AttributeError(name)

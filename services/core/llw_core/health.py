"""Liveness and readiness endpoints. No response body is propagated or logged."""

import asyncio
import logging
from collections.abc import Callable

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from llw_core.settings import Settings

_log = logging.getLogger("llw_core.health")

# LiteLLM `/health` is authenticated and calls the provider: use the liveliness probe.
_CHECKS = (
    ("anonymizer", "anonymizer_url", "/health"),
    ("ollama", "ollama_url", "/api/version"),
    ("litellm", "litellm_url", "/health/liveliness"),
)

ClientFactory = Callable[[float | httpx.Timeout], httpx.AsyncClient]


def default_client(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


async def _probe(client: httpx.AsyncClient, url: str) -> bool:
    try:
        response = await client.get(url)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    factory: ClientFactory = request.app.state.client_factory
    async with factory(settings.ready_timeout_s) as client:
        results = await asyncio.gather(
            *(_probe(client, getattr(settings, attr) + path) for _, attr, path in _CHECKS)
        )
    checks = {
        name: ("ok" if ok else "fail") for (name, _, _), ok in zip(_CHECKS, results, strict=True)
    }
    all_ok = all(results)
    for name, state in checks.items():
        if state == "fail":
            _log.warning("ready_check_failed", extra={"check": name, "outcome": "fail"})
    return JSONResponse(
        status_code=200 if all_ok else 503,
        content={"status": "ready" if all_ok else "not_ready", "checks": checks},
    )

from collections.abc import Callable

import httpx
from fastapi.testclient import TestClient

from llw_core.main import create_app
from llw_core.settings import Settings

Handler = Callable[[httpx.Request], httpx.Response]


def _factory(handler: Handler) -> Callable[[float | httpx.Timeout], httpx.AsyncClient]:
    def make(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=timeout)

    return make


def _client(settings: Settings, handler: Handler) -> TestClient:
    return TestClient(create_app(settings, _factory(handler)))


def test_health(settings: Settings) -> None:
    client = _client(settings, lambda r: httpx.Response(200))
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "x-request-id" in response.headers


def test_ready_all_ok(settings: Settings) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, text="body-not-propagated")

    response = _client(settings, handler).get("/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"anonymizer": "ok", "ollama": "ok", "litellm": "ok"},
    }
    assert sorted(seen) == ["/api/version", "/health", "/health/liveliness"]
    assert "body-not-propagated" not in response.text


def test_ready_one_down(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503 if request.url.host == "litellm" else 200)

    response = _client(settings, handler).get("/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"] == {"anonymizer": "ok", "ollama": "ok", "litellm": "fail"}


def test_ready_timeout(settings: Settings) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "ollama":
            raise httpx.ConnectTimeout("t", request=request)
        return httpx.Response(200)

    response = _client(settings, handler).get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["ollama"] == "fail"

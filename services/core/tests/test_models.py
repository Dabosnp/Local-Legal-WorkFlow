import httpx
import pytest
from fastapi.testclient import TestClient

from llw_core.main import create_app
from llw_core.settings import Settings

IDS = [
    "studio-locale",
    "archivio-locale",
    "studio-cloud-anonimizzato",
    "archivio-cloud-anonimizzato",
]


def _client(settings: Settings) -> TestClient:
    def fail(request: httpx.Request) -> httpx.Response:
        pytest.fail("chiamata HTTP in uscita non attesa")

    def factory(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(fail), timeout=timeout)

    return TestClient(create_app(settings, factory))


def _auth(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.core_internal_key.get_secret_value()}"}


def test_models_with_key(settings: Settings) -> None:
    response = _client(settings).get("/v1/models", headers=_auth(settings))
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    assert [m["id"] for m in body["data"]] == IDS
    assert all(m["object"] == "model" for m in body["data"])


def test_models_without_key(settings: Settings) -> None:
    assert _client(settings).get("/v1/models").status_code == 401


def test_models_without_user_headers_is_200(settings: Settings) -> None:
    response = _client(settings).get("/v1/models", headers=_auth(settings))
    assert response.status_code == 200


def test_models_with_user_headers_is_200(settings: Settings) -> None:
    headers = {**_auth(settings), "X-OpenWebUI-User-Id": "u-1"}
    assert _client(settings).get("/v1/models", headers=headers).status_code == 200

import io
import logging
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from llw_core.errors import CATALOG, CoreError, ErrorCode, error_body
from llw_core.logging_json import JsonFormatter
from llw_core.main import create_app
from llw_core.settings import Settings

ALLOWED_TYPES = {
    "authentication_error",
    "permission_error",
    "invalid_request_error",
    "not_found_error",
    "api_error",
}


def _app(settings: Settings) -> TestClient:
    def factory(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(200)), timeout=timeout
        )

    return TestClient(create_app(settings, factory), raise_server_exceptions=False)


def test_every_code_has_a_catalog_entry() -> None:
    assert set(CATALOG) == set(ErrorCode)
    for spec in CATALOG.values():
        assert spec.message
        assert spec.type in ALLOWED_TYPES
        assert 400 <= spec.status <= 599


def test_messages_have_no_interpolation_slots() -> None:
    for spec in CATALOG.values():
        assert "{" not in spec.message
        assert "%" not in spec.message
        # No control characters (e.g. a CR from an unescaped backslash sequence).
        if not all(ch.isprintable() for ch in spec.message):
            pytest.fail("messaggio del catalogo con caratteri non stampabili")


def test_core_error_str_is_only_the_code() -> None:
    assert str(CoreError(ErrorCode.AUTH_INVALID)) == "auth_invalid"


def test_error_body_shape() -> None:
    body = error_body(ErrorCode.NOT_FOUND)
    assert set(body) == {"error"}
    assert set(body["error"]) == {"message", "type", "code"}
    assert body["error"]["code"] == "not_found"


def test_core_error_handler(settings: Settings) -> None:
    app = create_app(settings)

    def raise_it() -> None:
        raise CoreError(ErrorCode.FORBIDDEN_ADMIN)

    app.add_api_route("/t", raise_it)
    response = TestClient(app).get("/t")
    assert response.status_code == 403
    assert response.json() == error_body(ErrorCode.FORBIDDEN_ADMIN)


def test_not_found_and_method_not_allowed(settings: Settings) -> None:
    client = _app(settings)
    missing = client.get("/nonexistent")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert missing.json()["error"]["message"] == "Risorsa non trovata."
    wrong = client.post("/health")
    assert wrong.status_code == 405
    assert wrong.json()["error"]["code"] == "method_not_allowed"


class _Body(BaseModel):
    value: int


def test_validation_error_does_not_echo_input(settings: Settings) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    app = create_app(settings)

    def route(body: _Body) -> None:
        return None

    app.add_api_route("/v", route, methods=["POST"])
    response = TestClient(app).post("/v", json={"value": marker})
    assert response.status_code == 422
    assert response.json() == error_body(ErrorCode.INVALID_REQUEST)
    if marker in response.text:
        pytest.fail("marker presente nel corpo del 422")


def test_unhandled_exception_is_500_without_details(settings: Settings) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    app = create_app(settings)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)

    def boom() -> None:
        raise RuntimeError(marker)

    app.add_api_route("/boom", boom)
    response = TestClient(app, raise_server_exceptions=False).get("/boom")
    logging.getLogger().removeHandler(handler)
    assert response.status_code == 500
    assert response.json() == error_body(ErrorCode.INTERNAL_ERROR)
    if marker in response.text or marker in stream.getvalue():
        pytest.fail("marker presente nella risposta o nei log")
    assert '"error_type": "RuntimeError"' in stream.getvalue()


def test_cloud_codes_match_the_plan_catalog() -> None:
    expected = {
        "anon_blocked": 503,
        "anon_text_too_large": 413,
        "chat_id_missing": 400,
        "conversation_forbidden": 403,
        "draft_not_found": 404,
        "draft_forbidden": 403,
        "draft_expired": 410,
        "draft_already_used": 409,
        "draft_changed": 409,
        "audit_unavailable": 503,
        "cloud_unavailable": 503,
        "cloud_timeout": 504,
        "cloud_error": 502,
    }
    for code, status in expected.items():
        assert CATALOG[ErrorCode(code)].status == status
    assert "Nessun invio" in CATALOG[ErrorCode.ANON_BLOCKED].message

"""Core authentication (ADR 009, INV-8): internal key, identity, admin role.

Static/unit part, always run: order of checks is key (401) -> identity (400) -> role (403).
"""

import base64
import io
import logging
import secrets
import uuid
from pathlib import Path
from typing import Annotated

import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from llw_core.api.admin import make_admin_router
from llw_core.auth import UserContext, require_internal_key, require_user
from llw_core.logging_json import JsonFormatter
from llw_core.main import create_app
from llw_core.settings import Settings


def _settings(tmp_path: Path) -> Settings:
    (tmp_path / "litellm_master_key").write_text(secrets.token_hex(24), encoding="utf-8")
    (tmp_path / "core_internal_key").write_text(secrets.token_hex(32), encoding="utf-8")
    (tmp_path / "audit_db_key").write_text(
        base64.b64encode(secrets.token_bytes(32)).decode(), encoding="utf-8"
    )
    return Settings(  # type: ignore[call-arg]
        _secrets_dir=tmp_path, audit_db_key_file=tmp_path / "audit_db_key"
    )


def _factory(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200)), timeout=timeout
    )


def _app(settings: Settings) -> FastAPI:
    app = create_app(settings, _factory)
    admin = make_admin_router()

    @admin.get("/admin-probe")
    def admin_probe() -> dict[str, str]:
        return {"ok": "admin"}

    app.include_router(admin)
    # PROBE-V1 (plan 004 step 2): stand-in for the /v1 routes that arrive at steps 3 and 5.
    probe = APIRouter(prefix="/v1", dependencies=[Depends(require_internal_key)])

    @probe.get("/models")
    def models_probe() -> dict[str, str]:
        return {"ok": "models"}

    @probe.post("/chat/completions")
    def chat_probe(user: Annotated[UserContext, Depends(require_user)]) -> dict[str, str]:
        return {"user_id": user.user_id}

    app.include_router(probe)
    return app


def _bearer(settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.core_internal_key.get_secret_value()}"}


def test_no_key_is_401(tmp_path: Path) -> None:
    client = TestClient(_app(_settings(tmp_path)))
    assert client.get("/v1/models").status_code == 401
    assert client.post("/v1/chat/completions", json={}).status_code == 401


def test_wrong_key_is_401(tmp_path: Path) -> None:
    client = TestClient(_app(_settings(tmp_path)))
    wrong = {"Authorization": f"Bearer {secrets.token_hex(32)}"}
    assert client.get("/v1/models", headers=wrong).status_code == 401


def test_valid_key_without_identity_is_400_on_chat(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = TestClient(_app(settings))
    body = {"model": "studio-locale", "messages": [{"role": "user", "content": "x"}]}
    response = client.post("/v1/chat/completions", json=body, headers=_bearer(settings))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "user_identity_missing"


def test_non_admin_is_403_and_admin_is_200(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = TestClient(_app(settings))
    base = {**_bearer(settings), "X-OpenWebUI-User-Id": "u-1"}
    for role in ("user", "pending"):
        r = client.get("/admin-probe", headers={**base, "X-OpenWebUI-User-Role": role})
        assert r.status_code == 403
    assert client.get("/admin-probe", headers=base).status_code == 403
    admin = client.get("/admin-probe", headers={**base, "X-OpenWebUI-User-Role": "admin"})
    assert admin.status_code == 200


def test_admin_role_does_not_override_a_wrong_key(tmp_path: Path) -> None:
    client = TestClient(_app(_settings(tmp_path)))
    headers = {
        "Authorization": f"Bearer {secrets.token_hex(32)}",
        "X-OpenWebUI-User-Id": "u-1",
        "X-OpenWebUI-User-Role": "admin",
    }
    assert client.get("/admin-probe", headers=headers).status_code == 401


def test_health_and_ready_are_open(tmp_path: Path) -> None:
    client = TestClient(_app(_settings(tmp_path)))
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200


def test_authorization_value_never_logged(tmp_path: Path) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    client = TestClient(_app(_settings(tmp_path)))  # create_app resets the root handlers
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)
    try:
        client.get("/v1/models", headers={"Authorization": f"Bearer {marker}"})
        client.get("/v1/models", headers={"Authorization": marker})
    finally:
        logging.getLogger().removeHandler(handler)
    if marker in stream.getvalue():
        pytest.fail("valore di Authorization presente nei log")
    assert '"event": "auth_rejected"' in stream.getvalue()

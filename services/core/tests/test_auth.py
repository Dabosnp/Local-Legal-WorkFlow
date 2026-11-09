import io
import logging
import secrets
import uuid
from typing import Annotated
from urllib.parse import quote

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from llw_core.api.admin import make_admin_router
from llw_core.auth import UserContext, require_internal_key, require_user
from llw_core.logging_json import JsonFormatter
from llw_core.main import create_app
from llw_core.settings import Settings


def _build(settings: Settings) -> FastAPI:
    app = create_app(settings)
    guarded = APIRouter(prefix="/probe", dependencies=[Depends(require_internal_key)])

    @guarded.get("/key")
    def key_only() -> dict[str, str]:
        return {"ok": "yes"}

    @guarded.get("/user")
    def user_only(user: Annotated[UserContext, Depends(require_user)]) -> dict[str, str]:
        return {"user_id": user.user_id, "name": user.name or ""}

    app.include_router(guarded)
    admin = make_admin_router()

    @admin.get("/admin-probe")
    def admin_probe() -> dict[str, str]:
        return {"ok": "admin"}

    app.include_router(admin)
    return app


@pytest.fixture
def key(settings: Settings) -> str:
    return settings.core_internal_key.get_secret_value()


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(_build(settings))


def _bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


def test_missing_authorization(client: TestClient) -> None:
    response = client.get("/probe/key")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "auth_invalid"
    assert "chiave interna" in response.json()["error"]["message"]


def test_basic_scheme_rejected(client: TestClient, key: str) -> None:
    assert client.get("/probe/key", headers={"Authorization": f"Basic {key}"}).status_code == 401


def test_empty_bearer_rejected(client: TestClient) -> None:
    assert client.get("/probe/key", headers={"Authorization": "Bearer "}).status_code == 401
    assert client.get("/probe/key", headers={"Authorization": "Bearer"}).status_code == 401


def test_wrong_key_same_and_different_length(client: TestClient, key: str) -> None:
    same = secrets.token_hex(len(key) // 2)
    assert client.get("/probe/key", headers=_bearer(same)).status_code == 401
    assert client.get("/probe/key", headers=_bearer("x")).status_code == 401
    assert client.get("/probe/key", headers=_bearer(key + "0")).status_code == 401


def test_correct_key(client: TestClient, key: str) -> None:
    assert client.get("/probe/key", headers=_bearer(key)).status_code == 200
    lower = {"Authorization": f"bearer {key}"}
    assert client.get("/probe/key", headers=lower).status_code == 200


def test_plaintext_key_not_kept_in_state(settings: Settings, key: str) -> None:
    app = create_app(settings)
    for name in ("settings", "client_factory", "internal_key_digest"):
        value = getattr(app.state, name)
        if isinstance(value, str) and value == key:
            pytest.fail("chiave in chiaro presente in app.state")
    assert len(app.state.internal_key_digest) == 32


def test_user_context_from_headers(client: TestClient, key: str) -> None:
    headers = {
        **_bearer(key),
        "X-OpenWebUI-User-Id": "u-1",
        "X-OpenWebUI-User-Name": quote("Mario Rossi"),
        "X-OpenWebUI-User-Email": "m@example.test",
        "X-OpenWebUI-User-Role": "user",
        "X-OpenWebUI-Chat-Id": "c-1",
    }
    response = client.get("/probe/user", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"user_id": "u-1", "name": "Mario Rossi"}


def test_repr_hides_name_and_email() -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    ctx = UserContext(user_id="u", name=marker, email=marker)
    if marker in repr(ctx) or marker in str(ctx):
        pytest.fail("marker presente nel repr")


def test_identity_missing_is_400(client: TestClient, key: str) -> None:
    response = client.get("/probe/user", headers=_bearer(key))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "user_identity_missing"


@pytest.mark.parametrize("bad", ["", "x" * 129, "a\x07b"])
def test_invalid_user_id_is_400(client: TestClient, key: str, bad: str) -> None:
    headers = {**_bearer(key), "X-OpenWebUI-User-Id": bad}
    assert client.get("/probe/user", headers=headers).status_code == 400


def test_user_id_128_chars_accepted(client: TestClient, key: str) -> None:
    headers = {**_bearer(key), "X-OpenWebUI-User-Id": "x" * 128}
    assert client.get("/probe/user", headers=headers).status_code == 200


@pytest.mark.parametrize("role", ["user", "pending", None])
def test_admin_rejected_for_non_admin(client: TestClient, key: str, role: str | None) -> None:
    headers = {**_bearer(key), "X-OpenWebUI-User-Id": "u"}
    if role:
        headers["X-OpenWebUI-User-Role"] = role
    response = client.get("/admin-probe", headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_admin"


def test_admin_allowed(client: TestClient, key: str) -> None:
    headers = {**_bearer(key), "X-OpenWebUI-User-Id": "u", "X-OpenWebUI-User-Role": "admin"}
    assert client.get("/admin-probe", headers=headers).status_code == 200


def test_admin_without_identity_is_400(client: TestClient, key: str) -> None:
    assert client.get("/admin-probe", headers=_bearer(key)).status_code == 400


def test_wrong_key_with_admin_role_is_401(client: TestClient) -> None:
    headers = {**_bearer("wrong"), "X-OpenWebUI-User-Id": "u", "X-OpenWebUI-User-Role": "admin"}
    assert client.get("/admin-probe", headers=headers).status_code == 401


def test_logs_do_not_contain_token_name_or_email(settings: Settings, key: str) -> None:
    app = _build(settings)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)
    client = TestClient(app)
    token = f"MARKER-PII-{uuid.uuid4()}"
    name = f"MARKER-PII-{uuid.uuid4()}"
    email = f"{uuid.uuid4()}@example.test"
    client.get("/probe/key", headers=_bearer(token))
    client.get(
        "/probe/user",
        headers={
            **_bearer(key),
            "X-OpenWebUI-User-Id": "user-42",
            "X-OpenWebUI-User-Name": quote(name),
            "X-OpenWebUI-User-Email": email,
        },
    )
    logging.getLogger().removeHandler(handler)
    logs = stream.getvalue()
    for secret in (token, name, email, key):
        if secret in logs:
            pytest.fail("valore sensibile presente nei log")
    assert '"event": "auth_rejected"' in logs
    assert '"user_id": "user-42"' in logs

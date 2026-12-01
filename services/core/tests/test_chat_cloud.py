import json
import uuid

import httpx
import pytest
from fakes import FakeAnonymizer, FakeOllama, HostRouter
from fastapi.testclient import TestClient

from llw_core.main import create_app
from llw_core.settings import Settings

NAME = "Ottorino Bergamaschi"


def _app(settings: Settings, anon: FakeAnonymizer) -> tuple[TestClient, HostRouter]:
    def litellm(request: httpx.Request) -> httpx.Response:
        pytest.fail("chiamata a litellm in modalità bozza")

    router = HostRouter({"anonymizer": anon, "litellm": litellm, "ollama": FakeOllama()})
    return TestClient(create_app(settings, router.factory), raise_server_exceptions=False), router


def _headers(auth: dict[str, str], chat: str | None = "chat-1") -> dict[str, str]:
    out = dict(auth)
    if chat:
        out["X-OpenWebUI-Chat-Id"] = chat
    return out


def _body(stream: bool, text: str = f"Scrivi a {NAME}") -> dict[str, object]:
    return {
        "model": "studio-cloud-anonimizzato",
        "stream": stream,
        "messages": [
            {"role": "system", "content": "system del client"},
            {"role": "user", "content": "vecchio"},
            {"role": "assistant", "content": "risposta"},
            {"role": "user", "content": text},
        ],
    }


@pytest.mark.parametrize("stream", [False, True])
def test_creates_a_pending_draft_and_returns_the_preview(
    stream: bool, settings: Settings, auth_headers: dict[str, str]
) -> None:
    anon = FakeAnonymizer({NAME: "PERSONA"})
    client, router = _app(settings, anon)
    r = client.post("/v1/chat/completions", json=_body(stream), headers=_headers(auth_headers))
    assert r.status_code == 200
    assert "Anteprima" in r.text and "[PERSONA_1]" in r.text
    assert "non è ancora disponibile" not in r.text
    assert len(anon.requests) == 1 and router.count("litellm") == 0
    # Only the last user message is analysed (D1, D6).
    assert anon.bodies[0]["text"] == f"Scrivi a {NAME}"
    rows = client.app.state.store.db.connection.execute(  # type: ignore[attr-defined]
        "SELECT state FROM drafts"
    ).fetchall()
    assert [r[0] for r in rows] == ["pending"]


def test_errors_create_no_draft_and_never_call_litellm(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    anon = FakeAnonymizer({NAME: "PERSONA"}, status=503)
    client, router = _app(settings, anon)
    for stream in (False, True):
        r = client.post("/v1/chat/completions", json=_body(stream), headers=_headers(auth_headers))
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "anon_blocked"
        assert "Nessun invio" in r.json()["error"]["message"]
    assert router.count("litellm") == 0
    conn = client.app.state.store.db.connection  # type: ignore[attr-defined]
    assert conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0


def test_missing_chat_id_is_blocked_before_the_anonymizer(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    anon = FakeAnonymizer({NAME: "PERSONA"})
    client, router = _app(settings, anon)
    r = client.post(
        "/v1/chat/completions", json=_body(False), headers=_headers(auth_headers, chat=None)
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "chat_id_missing"
    assert anon.requests == [] and router.count("litellm") == 0


def test_logs_have_ids_and_counts_only(
    settings: Settings, auth_headers: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    anon = FakeAnonymizer({NAME: "PERSONA"})
    client, _ = _app(settings, anon)
    client.post(
        "/v1/chat/completions",
        json=_body(False, f"{NAME} {marker}"),
        headers=_headers(auth_headers),
    )
    out = capsys.readouterr().out
    events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    done = [e for e in events if e["event"] == "chat_completion"]
    assert done and done[0]["outcome"] == "draft_created" and "draft_id" in done[0]
    for secret in (NAME, marker):
        if secret in out:
            pytest.fail("contenuto nei log")

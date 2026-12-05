import asyncio
import json
import uuid
from typing import Any

import httpx
import pytest
from fakes import FakeAnonymizer, FakeLiteLLM, HostRouter
from fastapi.testclient import TestClient
from helpers_cloud import CF, NAME, chat_body, headers, make_app

from llw_core.settings import Settings

VALUES = {NAME: "PERSONA", CF: "CF"}


def _setup(
    settings: Settings, auth: dict[str, str], lite: FakeLiteLLM | None = None
) -> tuple[TestClient, HostRouter, FakeLiteLLM, dict[str, Any]]:
    fake = lite or FakeLiteLLM()
    client, router = make_app(settings, FakeAnonymizer(VALUES), fake)
    r = client.post("/v1/chat/completions", json=chat_body(), headers=headers(auth))
    assert r.status_code == 200
    draft = client.get("/drafts/current", headers=headers(auth)).json()
    return client, router, fake, draft


def _approve(client: TestClient, auth: dict[str, str], draft: dict[str, Any], **kw: Any) -> Any:
    sha = kw.pop("sha", draft["payload_sha256"])
    return client.post(
        f"/drafts/{draft['draft_id']}/approve",
        json={"draft_sha256": sha},
        headers=headers(auth, **kw),
    )


def _conn(client: TestClient) -> Any:
    return client.app.state.store.db.connection  # type: ignore[attr-defined]


def test_current_after_approval_says_already_used_then_finds_the_next_draft(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    # The Action finds the draft through /drafts/current: a second click must read
    # "already approved", not "not found" (owner browser test, plan 007 step 16).
    client, _, lite, draft = _setup(settings, auth_headers)
    assert _approve(client, auth_headers, draft).status_code == 200
    again = client.get("/drafts/current", headers=headers(auth_headers))
    assert again.status_code == 409 and again.json()["error"]["code"] == "draft_already_used"
    assert len(lite.requests) == 1
    other_chat = client.get("/drafts/current", headers=headers(auth_headers, chat="chat-9"))
    assert other_chat.status_code == 404
    other_user = client.get("/drafts/current", headers=headers(auth_headers, user="x"))
    assert other_user.status_code == 404
    r = client.post("/v1/chat/completions", json=chat_body(), headers=headers(auth_headers))
    assert r.status_code == 200
    nxt = client.get("/drafts/current", headers=headers(auth_headers))
    assert nxt.status_code == 200 and nxt.json()["draft_id"] != draft["draft_id"]


def test_current_with_only_an_expired_draft_says_expired(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, router, _, _ = _setup(settings, auth_headers)
    _conn(client).execute("UPDATE drafts SET expires_at=1")
    r = client.get("/drafts/current", headers=headers(auth_headers))
    assert r.status_code == 410 and r.json()["error"]["code"] == "draft_expired"
    assert router.count("litellm") == 0


def test_happy_path_sends_exact_bytes_and_reidentifies(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    lite = FakeLiteLLM("Gentile [PERSONA_1], ecco [PERSONA_99] e PERSONA_1")
    client, _, lite, draft = _setup(settings, auth_headers, lite)
    r = _approve(client, auth_headers, draft)
    assert r.status_code == 200
    body = r.json()
    assert body["content"].startswith(f"Gentile {NAME}, ecco [PERSONA_99]")
    assert len(body["warnings"]) == 2 and body["audit_seq"] == 2
    assert len(lite.requests) == 1
    sent = lite.requests[0].content
    stored = _conn(client).execute("SELECT payload_sha256 FROM drafts").fetchone()[0]
    import hashlib

    assert hashlib.sha256(sent).hexdigest() == stored == draft["payload_sha256"]
    if NAME.encode() in sent or CF.encode() in sent:
        pytest.fail("valore reale nel payload inviato")
    conn = _conn(client)
    assert conn.execute("SELECT state FROM drafts").fetchone()[0] == "sent"
    rows = conn.execute(
        "SELECT event, outcome, prompt_tokens FROM audit_log ORDER BY seq"
    ).fetchall()
    assert [(r[0], r[1]) for r in rows] == [("send", "pending"), ("result", "ok")]
    assert rows[1][2] == 11
    audit = client.app.state.audit  # type: ignore[attr-defined]
    assert audit.verify(conn).ok
    turns = conn.execute("SELECT role FROM turns ORDER BY seq").fetchall()
    assert [t[0] for t in turns] == ["user", "assistant"]


@pytest.mark.parametrize(
    "case",
    ["not_found", "other_user", "other_chat", "wrong_sha", "expired", "used", "tampered_db"],
)
def test_failed_checks_never_call_litellm(
    case: str, settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, router, lite, draft = _setup(settings, auth_headers)
    conn = _conn(client)
    expected = {
        "not_found": 404,
        "other_user": 403,
        "other_chat": 403,
        "wrong_sha": 409,
        "expired": 410,
        "used": 409,
        "tampered_db": 409,
    }[case]
    if case == "not_found":
        r = client.post(
            f"/drafts/{uuid.uuid4()}/approve",
            json={"draft_sha256": draft["payload_sha256"]},
            headers=headers(auth_headers),
        )
    elif case == "other_user":
        r = _approve(client, auth_headers, draft, user="u-other")
    elif case == "other_chat":
        r = _approve(client, auth_headers, draft, chat="chat-2")
    elif case == "wrong_sha":
        r = _approve(client, auth_headers, draft, sha="0" * 64)
    elif case == "expired":
        conn.execute("UPDATE drafts SET expires_at=1")
        r = _approve(client, auth_headers, draft)
    elif case == "used":
        conn.execute("UPDATE drafts SET state='approved'")
        r = _approve(client, auth_headers, draft)
    else:
        # The stored hash is changed together with a different encrypted payload.
        conn.execute("UPDATE drafts SET payload_sha256=?", ("1" * 64,))
        r = _approve(client, auth_headers, draft, sha="1" * 64)
    assert r.status_code == expected
    assert lite.requests == [] and router.count("litellm") == 0
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0


def test_altered_encrypted_payload_blocks(settings: Settings, auth_headers: dict[str, str]) -> None:
    client, _, lite, draft = _setup(settings, auth_headers)
    conn = _conn(client)
    blob = bytearray(conn.execute("SELECT payload_enc FROM drafts").fetchone()[0])
    blob[-1] ^= 1
    conn.execute("UPDATE drafts SET payload_enc=?", (bytes(blob),))
    r = _approve(client, auth_headers, draft)
    assert r.status_code >= 400 and lite.requests == []
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0


def test_real_value_in_payload_is_blocked_unless_unmasked_by_the_user(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, lite, draft = _setup(settings, auth_headers)
    # A value of the mapping appears in the text with no user consent: forged payload+hash.
    from llw_core.cloud import payload as pm

    conn = _conn(client)
    store = client.app.state.store  # type: ignore[attr-defined]
    row = conn.execute("SELECT id FROM drafts").fetchone()
    leaked = pm.build("studio-cloud", [{"role": "user", "content": f"ciao {NAME}"}], 10)
    conn.execute(
        "UPDATE drafts SET payload_enc=?, payload_sha256=?",
        (
            store._enc(leaked.decode(), "drafts", "payload", row[0]),
            pm.sha256_hex(leaked),
        ),
    )
    r = _approve(client, auth_headers, draft, sha=pm.sha256_hex(leaked))
    assert r.status_code == 503 and lite.requests == []
    if NAME in r.text:
        pytest.fail("valore reale nella risposta")
    # With the same value recorded as unmasked by the author (F-12 remove) it is accepted.
    conn.execute(
        "UPDATE drafts SET unmasked_enc=?",
        (store._enc(json.dumps([NAME]), "drafts", "unmasked", row[0]),),
    )
    ok = _approve(client, auth_headers, draft, sha=pm.sha256_hex(leaked))
    assert ok.status_code == 200 and len(lite.requests) == 1


def test_audit_failure_means_no_send_and_draft_stays_pending(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, lite, draft = _setup(settings, auth_headers)
    conn = _conn(client)
    conn.execute("DROP TRIGGER audit_log_no_update")
    conn.execute("DROP TABLE audit_log")
    conn.execute("CREATE TABLE audit_log (x INTEGER)")
    r = _approve(client, auth_headers, draft)
    assert r.status_code == 503 and r.json()["error"]["code"] == "audit_unavailable"
    assert lite.requests == []
    assert conn.execute("SELECT state FROM drafts").fetchone()[0] == "pending"


@pytest.mark.parametrize(
    ("lite", "status", "code", "outcome"),
    [
        (FakeLiteLLM(raises=httpx.ConnectError("x")), 503, "cloud_unavailable", "not_sent"),
        (FakeLiteLLM(raises=httpx.ReadTimeout("x")), 504, "cloud_timeout", "uncertain"),
        (FakeLiteLLM(status=500), 502, "cloud_error", "provider_error"),
    ],
)
def test_cloud_failures_are_recorded_and_not_retried(
    lite: FakeLiteLLM,
    status: int,
    code: str,
    outcome: str,
    settings: Settings,
    auth_headers: dict[str, str],
) -> None:
    client, _, lite, draft = _setup(settings, auth_headers, lite)
    r = _approve(client, auth_headers, draft)
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert len(lite.requests) == 1
    conn = _conn(client)
    rows = conn.execute("SELECT event, outcome FROM audit_log ORDER BY seq").fetchall()
    assert [tuple(x) for x in rows] == [("send", "pending"), ("result", outcome)]
    assert conn.execute("SELECT state FROM drafts").fetchone()[0] == "failed"
    again = _approve(client, auth_headers, draft)
    assert again.status_code == 409 and len(lite.requests) == 1


def test_concurrent_approvals_send_once(settings: Settings, auth_headers: dict[str, str]) -> None:
    client, _, lite, draft = _setup(settings, auth_headers)

    async def both() -> list[int]:
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://core") as ac:
            body = {"draft_sha256": draft["payload_sha256"]}
            h = headers(auth_headers)
            url = f"/drafts/{draft['draft_id']}/approve"
            rs = await asyncio.gather(
                ac.post(url, json=body, headers=h), ac.post(url, json=body, headers=h)
            )
            return sorted(r.status_code for r in rs)

    assert asyncio.run(both()) == [200, 409]
    assert len(lite.requests) == 1


def test_logs_have_ids_and_outcomes_only(
    settings: Settings, auth_headers: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    client, _, _, draft = _setup(settings, auth_headers, FakeLiteLLM(f"{marker} [PERSONA_1]"))
    _approve(client, auth_headers, draft)
    out = capsys.readouterr().out
    sends = [json.loads(x) for x in out.splitlines() if x.startswith("{") and '"cloud_send"' in x]
    assert len(sends) == 1 and sends[0]["outcome"] == "ok" and sends[0]["draft_id"]
    for value in (marker, NAME, CF, draft["payload_sha256"]):
        if value in out:
            pytest.fail("contenuto nei log")


def test_turn_after_remove_does_not_carry_the_unmasked_value_into_the_next_draft(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    # Review round 1, finding 1: chat -> remove -> approve -> second turn -> approve.
    client, _, lite, draft = _setup(settings, auth_headers)
    patched = client.patch(
        f"/drafts/{draft['draft_id']}",
        json={"expected_sha256": draft["payload_sha256"], "remove": ["[PERSONA_1]"]},
        headers=headers(auth_headers),
    )
    assert patched.status_code == 200
    first = _approve(
        client, auth_headers, {**draft, "payload_sha256": patched.json()["payload_sha256"]}
    )
    assert first.status_code == 200
    if NAME.encode() not in lite.requests[0].content:
        pytest.fail("il valore sbloccato doveva essere nel primo invio")
    r = client.post(
        "/v1/chat/completions", json=chat_body("Un'altra domanda"), headers=headers(auth_headers)
    )
    assert r.status_code == 200
    second_draft = client.get("/drafts/current", headers=headers(auth_headers)).json()
    second = _approve(client, auth_headers, second_draft)
    assert second.status_code == 200
    assert len(lite.requests) == 2
    if NAME.encode() in lite.requests[1].content:
        pytest.fail("valore reale nel secondo payload")


def test_assistant_turn_repeating_the_unmasked_value_does_not_block_the_next_draft(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    # Review round 2, finding 1: the cloud repeats the value unmasked with remove.
    client, _, lite, draft = _setup(settings, auth_headers, FakeLiteLLM(f"Certo, {NAME}."))
    patched = client.patch(
        f"/drafts/{draft['draft_id']}",
        json={"expected_sha256": draft["payload_sha256"], "remove": ["[PERSONA_1]"]},
        headers=headers(auth_headers),
    )
    assert patched.status_code == 200
    first = _approve(
        client, auth_headers, {**draft, "payload_sha256": patched.json()["payload_sha256"]}
    )
    assert first.status_code == 200
    if NAME not in first.json()["content"]:
        pytest.fail("la risposta all'utente doveva contenere il valore")
    r = client.post(
        "/v1/chat/completions", json=chat_body("Un'altra domanda"), headers=headers(auth_headers)
    )
    assert r.status_code == 200
    second_draft = client.get("/drafts/current", headers=headers(auth_headers)).json()
    second = _approve(client, auth_headers, second_draft)
    assert second.status_code == 200
    if NAME.encode() in lite.requests[1].content:
        pytest.fail("valore reale nel secondo payload")


def test_unexpected_error_after_commit_is_recorded_as_uncertain(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    # Review round 1, finding 2.
    client, _, lite, draft = _setup(settings, auth_headers, FakeLiteLLM(raises=RuntimeError("x")))
    r = _approve(client, auth_headers, draft)
    assert r.status_code == 502 and r.json()["error"]["code"] == "cloud_uncertain"
    assert "non noto" in r.json()["error"]["message"]
    conn = _conn(client)
    rows = conn.execute("SELECT event, outcome, error_type FROM audit_log ORDER BY seq").fetchall()
    assert [tuple(x) for x in rows] == [
        ("send", "pending", ""),
        ("result", "uncertain", "internal"),
    ]
    assert conn.execute("SELECT state FROM drafts").fetchone()[0] == "failed"
    assert len(lite.requests) == 1


def test_cancellation_after_commit_writes_uncertain_and_is_not_swallowed(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, _, draft = _setup(settings, auth_headers)
    approver = client.app.state.approver  # type: ignore[attr-defined]
    from llw_core.auth import UserContext

    async def cancelled(_body: bytes) -> None:
        raise asyncio.CancelledError

    approver._litellm.send = cancelled

    async def run() -> None:
        ctx = UserContext(user_id="u-test", role="user", name="x", chat_id="chat-1")
        await approver.approve(ctx, draft["draft_id"], draft["payload_sha256"])

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run())
    conn = _conn(client)
    rows = conn.execute("SELECT event, outcome FROM audit_log ORDER BY seq").fetchall()
    assert [tuple(x) for x in rows] == [("send", "pending"), ("result", "uncertain")]
    assert conn.execute("SELECT state FROM drafts").fetchone()[0] == "failed"


def test_payload_has_no_temperature(settings: Settings, auth_headers: dict[str, str]) -> None:
    # Owner browser test: the provider default must apply, the bytes are never altered.
    client, _, lite, draft = _setup(settings, auth_headers)
    assert _approve(client, auth_headers, draft).status_code == 200
    assert set(json.loads(lite.requests[0].content)) == {"model", "messages", "max_tokens"}

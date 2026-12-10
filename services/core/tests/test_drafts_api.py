import uuid
from typing import Any

import pytest
from fakes import FakeAnonymizer, HostRouter
from fastapi.testclient import TestClient
from helpers_cloud import CF, NAME, chat_body, headers, make_app

from llw_core.settings import Settings

VALUES = {NAME: "PERSONA", CF: "CF"}


def _draft(
    settings: Settings, auth: dict[str, str], text: str = f"Scrivi a {NAME} cf {CF}"
) -> tuple[TestClient, HostRouter, dict[str, Any]]:
    client, router = make_app(settings, FakeAnonymizer(VALUES))
    r = client.post("/v1/chat/completions", json=chat_body(text), headers=headers(auth))
    assert r.status_code == 200
    current = client.get("/drafts/current", headers=headers(auth))
    assert current.status_code == 200
    return client, router, current.json()


def test_get_returns_the_view_for_the_author_only(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, router, draft = _draft(settings, auth_headers)
    did = draft["draft_id"]
    r = client.get(f"/drafts/{did}", headers=headers(auth_headers))
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "draft_id",
        "state",
        "expires_at",
        "payload_sha256",
        "preview_markdown",
        "pseudonymized_messages",
        "entity_counts",
    }
    assert body["state"] == "pending" and body["entity_counts"] == {"CF": 1, "PERSONA": 1}
    assert NAME not in str(body["pseudonymized_messages"])
    other = client.get(f"/drafts/{did}", headers=headers(auth_headers, user="u-other"))
    assert other.status_code == 403 and other.json()["error"]["code"] == "draft_forbidden"
    assert client.get(f"/drafts/{uuid.uuid4()}", headers=headers(auth_headers)).status_code == 404
    assert router.count("litellm") == 0


def test_current_is_per_user_and_chat(settings: Settings, auth_headers: dict[str, str]) -> None:
    client, _, _ = _draft(settings, auth_headers)
    other_chat = client.get("/drafts/current", headers=headers(auth_headers, chat="chat-9"))
    assert other_chat.status_code == 404
    other_user = client.get("/drafts/current", headers=headers(auth_headers, user="x"))
    assert other_user.status_code == 404
    no_chat = client.get("/drafts/current", headers=headers(auth_headers, chat=None))
    assert no_chat.status_code == 400


def test_legend_can_be_disabled(settings: Settings, auth_headers: dict[str, str]) -> None:
    off = settings.model_copy(update={"preview_legend": False})
    _, _, draft = _draft(off, auth_headers)
    assert NAME not in draft["preview_markdown"] and "Legenda" not in draft["preview_markdown"]


def test_patch_add_masks_every_occurrence(settings: Settings, auth_headers: dict[str, str]) -> None:
    text = f"{NAME} e Marta Rossi, poi marta rossi ancora e martarossi"
    client, router, draft = _draft(settings, auth_headers, text)
    r = client.patch(
        f"/drafts/{draft['draft_id']}",
        json={
            "expected_sha256": draft["payload_sha256"],
            "add": [{"text": "Marta Rossi", "type": "PERSONA"}],
        },
        headers=headers(auth_headers),
    )
    assert r.status_code == 200
    body = r.json()
    last = body["pseudonymized_messages"][-1]["content"]
    assert last == "[PERSONA_1] e [PERSONA_2], poi [PERSONA_2] ancora e martarossi"
    assert body["payload_sha256"] != draft["payload_sha256"]
    assert body["entity_counts"] == {"PERSONA": 2}
    assert "1 aggiunte, 0 rimosse" in body["preview_markdown"]
    assert router.count("litellm") == 0


def test_patch_add_requires_the_value_in_the_text_without_echo(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, draft = _draft(settings, auth_headers)
    marker = f"MARKER-PII-{uuid.uuid4()}"
    r = client.patch(
        f"/drafts/{draft['draft_id']}",
        json={
            "expected_sha256": draft["payload_sha256"],
            "add": [{"text": marker, "type": "PERSONA"}],
        },
        headers=headers(auth_headers),
    )
    assert r.status_code == 422 and marker not in r.text


def test_patch_remove_restores_the_value_and_records_it_as_unmasked(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, draft = _draft(settings, auth_headers)
    r = client.patch(
        f"/drafts/{draft['draft_id']}",
        json={"expected_sha256": draft["payload_sha256"], "remove": ["[PERSONA_1]"]},
        headers=headers(auth_headers),
    )
    assert r.status_code == 200
    body = r.json()
    assert NAME in body["pseudonymized_messages"][-1]["content"]
    assert body["entity_counts"] == {"CF": 1}
    assert "0 aggiunte, 1 rimosse" in body["preview_markdown"]
    conn = client.app.state.store.db.connection  # type: ignore[attr-defined]
    assert conn.execute("SELECT manual_removed FROM drafts").fetchone()[0] == 1
    assert conn.execute("SELECT unmasked_enc FROM drafts").fetchone()[0] is not None
    unknown = client.patch(
        f"/drafts/{draft['draft_id']}",
        json={"expected_sha256": body["payload_sha256"], "remove": ["[PERSONA_77]"]},
        headers=headers(auth_headers),
    )
    assert unknown.status_code == 422


def test_patch_with_stale_hash_and_wrong_state(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, draft = _draft(settings, auth_headers)
    url = f"/drafts/{draft['draft_id']}"
    sha = draft["payload_sha256"]
    stale = client.patch(
        url,
        json={"expected_sha256": "0" * 64, "remove": ["[PERSONA_1]"]},
        headers=headers(auth_headers),
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "draft_changed"
    body = {"expected_sha256": sha, "remove": ["[PERSONA_1]"]}
    assert (
        client.patch(url, json=body, headers=headers(auth_headers, user="u-other")).status_code
        == 403
    )
    assert (
        client.patch(url, json=body, headers=headers(auth_headers, chat="chat-2")).status_code
        == 403
    )
    conn = client.app.state.store.db.connection  # type: ignore[attr-defined]
    conn.execute("UPDATE drafts SET state='approved'")
    used = client.patch(url, json=body, headers=headers(auth_headers))
    assert used.status_code == 409 and used.json()["error"]["code"] == "draft_already_used"
    conn.execute("UPDATE drafts SET state='pending', expires_at=1")
    assert client.patch(url, json=body, headers=headers(auth_headers)).status_code == 410


def test_values_never_reach_logs(
    settings: Settings, auth_headers: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    client, _, draft = _draft(settings, auth_headers)
    marker = f"MARKER-PII-{uuid.uuid4()}"
    url = f"/drafts/{draft['draft_id']}"
    sha = draft["payload_sha256"]
    client.patch(
        url,
        json={"expected_sha256": sha, "add": [{"text": marker, "type": "CF"}]},
        headers=headers(auth_headers),
    )
    client.patch(
        url, json={"expected_sha256": sha, "remove": ["[PERSONA_1]"]}, headers=headers(auth_headers)
    )
    out = capsys.readouterr().out
    for value in (marker, NAME, CF):
        if value in out:
            pytest.fail("valore nei log")


def test_approval_returns_the_display_markdown_besides_the_legacy_fields(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    from fakes import FakeLiteLLM

    lite = FakeLiteLLM("Ho scritto a [PERSONA_1].")
    client, router = make_app(settings, FakeAnonymizer(VALUES), lite)
    client.post("/v1/chat/completions", json=chat_body(), headers=headers(auth_headers))
    draft = client.get("/drafts/current", headers=headers(auth_headers)).json()
    r = client.post(
        f"/drafts/{draft['draft_id']}/approve",
        json={"draft_sha256": draft["payload_sha256"]},
        headers=headers(auth_headers),
    )
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"content", "warnings", "audit_seq", "display_markdown"}
    assert body["content"] == f"Ho scritto a {NAME}." and body["audit_seq"] >= 1
    shown = body["display_markdown"]
    assert shown.startswith("**Risposta del cloud") and f"Ho scritto a {NAME}." in shown
    assert shown.count("<details") == 1 and draft["payload_sha256"] in shown
    assert router.count("litellm") == 1

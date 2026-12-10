"""GET /rag/status and POST /rag/reindex (plan 008, step 14): admin only, no content, no echo."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers_cloud import headers

from llw_core.errors import CATALOG, ErrorCode
from llw_core.main import create_app
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB
from llw_core.settings import Settings

MARKER = "MARKER-PII-NOME"


@pytest.fixture
def rag(tmp_path: Path) -> RagSettings:
    return RagSettings(
        archive_root=tmp_path / "archive",
        index_dir=tmp_path / "idx",
        embed_model_digest="sha256:" + "ab" * 32,
    )


@pytest.fixture
def state(rag: RagSettings) -> StateDB:
    return StateDB(rag.index_dir / "state.db", index_dir=rag.index_dir)


@pytest.fixture
def client(settings: Settings, rag: RagSettings, state: StateDB) -> TestClient:
    return TestClient(create_app(settings, rag_settings=rag, start_rag_worker=False))


def admin(auth: dict[str, str]) -> dict[str, str]:
    return headers(auth, role="admin")


def seed(state: StateDB, rel: str, doc_state: str, **fields: object) -> int:
    doc_id = state.add_document(
        rel_path=rel, cliente="C", fascicolo="F", size=1, mtime_ns=1, sha256="0" * 64,
        file_type="pdf",
    ).doc_id  # fmt: skip
    if doc_state != "queued":
        state.transition(doc_id, "processing")
        state.transition(doc_id, doc_state, "encrypted" if doc_state == "failed" else None)
    if fields:
        state.update_fields(doc_id, **fields)
    return doc_id


def test_status_shape_and_counts(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    seed(state, f"C/F/{MARKER}.pdf", "failed", attempts=1)
    seed(state, "C/F/b.pdf", "indexed", low_text=1)
    seed(state, "C/F/c.pdf", "indexed")
    seed(state, "C/F/d.pdf", "queued")
    state.set_worker_status(state="idle", heartbeat_at=100.0, last_scan_at=90.0,
                            archive_available=True)  # fmt: skip
    r = client.get("/rag/status", headers=admin(auth_headers))
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"worker", "counts", "embed_model", "failed", "low_text"}
    assert set(body["worker"]) == {
        "state", "heartbeat_at", "last_scan_at", "archive_available", "message_code",
        "pending_deletions", "deletion_confirmation",
    }  # fmt: skip
    assert body["worker"]["pending_deletions"] is None
    assert body["worker"]["deletion_confirmation"] is None
    assert body["worker"]["archive_available"] is True
    assert body["counts"]["indexed"] == 2 and body["counts"]["failed"] == 1
    assert body["counts"]["queued"] == 1 and body["counts"]["low_text"] == 1
    assert set(body["embed_model"]) == {"name", "digest_ok"}
    assert body["failed"][0]["rel_path"] == f"C/F/{MARKER}.pdf"
    assert set(body["failed"][0]) == {"doc_id", "rel_path", "error_code", "attempts", "updated_at"}
    assert body["failed"][0]["error_code"] == "encrypted"
    assert body["low_text"] == [{"doc_id": 2, "rel_path": "C/F/b.pdf"}]


def test_status_lists_are_paginated(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    for i in range(5):
        seed(state, f"C/F/{i}.pdf", "failed")
    page = client.get("/rag/status?limit=2&offset=2", headers=admin(auth_headers)).json()
    assert [d["doc_id"] for d in page["failed"]] == [3, 4]
    assert client.get("/rag/status?limit=0", headers=admin(auth_headers)).status_code == 422
    assert client.get("/rag/status?limit=501", headers=admin(auth_headers)).status_code == 422


def test_status_digest_flag_follows_the_worker_message(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    ok = client.get("/rag/status", headers=admin(auth_headers)).json()["embed_model"]
    assert ok["digest_ok"] is True and ok["name"] == "bge-m3:567m"
    state.set_worker_status(message_code="embed_model_mismatch")
    bad = client.get("/rag/status", headers=admin(auth_headers)).json()
    assert bad["embed_model"]["digest_ok"] is False
    assert bad["worker"]["message_code"] == "embed_model_mismatch"


def test_reindex_all_and_folder(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    r = client.post("/rag/reindex", json={"scope": "folder", "path": "Cliente/Fascicolo"},
                    headers=admin(auth_headers))  # fmt: skip
    assert r.status_code == 202 and isinstance(r.json()["request_id"], int)
    taken = state.take_reindex_requests()
    assert [(t.scope, t.rel_prefix, t.requested_by) for t in taken] == [
        ("folder", "Cliente/Fascicolo", "u-test")
    ]
    r = client.post("/rag/reindex", json={"scope": "all"}, headers=admin(auth_headers))
    assert r.status_code == 202


def test_reindex_pending_is_409(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = {"scope": "folder", "path": "A/B"}
    assert client.post("/rag/reindex", json=body, headers=admin(auth_headers)).status_code == 202
    again = client.post("/rag/reindex", json=body, headers=admin(auth_headers))
    assert again.status_code == 409 and again.json()["error"]["code"] == "rag_reindex_pending"
    other = {"scope": "folder", "path": "A/C"}
    assert client.post("/rag/reindex", json=other, headers=admin(auth_headers)).status_code == 202


@pytest.mark.parametrize(
    "body",
    [
        {"scope": "folder", "path": "/etc"},
        {"scope": "folder", "path": f"{MARKER}/../x"},
        {"scope": "folder", "path": f"..{MARKER}/.."},
        {"scope": "folder", "path": f"{MARKER}\\x"},
        {"scope": "folder", "path": f"{MARKER}\x00"},
        {"scope": "folder", "path": f"{MARKER}\n"},
        {"scope": "folder", "path": "C:/x"},
        {"scope": "folder", "path": ""},
        {"scope": "folder"},
        {"scope": "all", "path": "A"},
        {"scope": "everything"},
        {},
    ],
)
def test_reindex_invalid_bodies_are_422_without_echo(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, object]
) -> None:
    r = client.post("/rag/reindex", json=body, headers=admin(auth_headers))
    assert r.status_code == 422
    assert MARKER not in r.text and r.json()["error"]["code"] == "invalid_request"


def test_unreadable_state_is_503(
    settings: Settings, tmp_path: Path, auth_headers: dict[str, str]
) -> None:
    blocked = tmp_path / "file-not-dir"
    blocked.write_text("x", encoding="utf-8")
    rag = RagSettings(archive_root=tmp_path / "a", index_dir=blocked / "idx")
    c = TestClient(create_app(settings, rag_settings=rag, start_rag_worker=False))
    r = c.get("/rag/status", headers=admin(auth_headers))
    assert r.status_code == 503 and r.json()["error"]["code"] == "rag_unavailable"


def test_events_are_logged_without_paths(
    client: TestClient, state: StateDB, auth_headers: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    seed(state, f"C/F/{MARKER}.pdf", "failed")
    with caplog.at_level(logging.INFO):
        client.get("/rag/status", headers=admin(auth_headers))
        client.post("/rag/reindex", json={"scope": "folder", "path": f"C/{MARKER}"},
                    headers=admin(auth_headers))  # fmt: skip
    names = {r.getMessage() for r in caplog.records}
    assert {"rag_status", "rag_reindex_requested"} <= names
    assert MARKER not in " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def test_catalogue_entries_are_italian() -> None:
    assert CATALOG[ErrorCode.RAG_REINDEX_PENDING].status == 409
    assert CATALOG[ErrorCode.RAG_UNAVAILABLE].status == 503
    assert "indicizzazione" in CATALOG[ErrorCode.RAG_REINDEX_PENDING].message.lower()


# POST /rag/confirm-deletions (plan 009, step 4; D15, T-36) ------------------------------------


def pause(state: StateDB, missing: int = 6) -> None:
    state.set_worker_status(message_code="mass_deletion_paused", paused_deletions=missing)


def confirm(client: TestClient, auth: dict[str, str], body: object) -> object:
    return client.post("/rag/confirm-deletions", json=body, headers=admin(auth))


def test_status_shows_the_pending_deletions_and_the_last_confirmation(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    pause(state, 6)
    worker = client.get("/rag/status", headers=admin(auth_headers)).json()["worker"]
    assert worker["pending_deletions"] == 6 and worker["message_code"] == "mass_deletion_paused"
    assert worker["deletion_confirmation"] is None
    cid = state.add_deletion_confirmation(6, "u-test")
    worker = client.get("/rag/status", headers=admin(auth_headers)).json()["worker"]
    assert worker["deletion_confirmation"] == {"id": cid, "outcome": None}
    state.take_deletion_confirmation()
    state.finish_deletion_confirmation(cid, "applied")
    worker = client.get("/rag/status", headers=admin(auth_headers)).json()["worker"]
    assert worker["deletion_confirmation"] == {"id": cid, "outcome": "applied"}


def test_confirm_deletions_is_accepted_with_the_displayed_count(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    pause(state, 6)
    r = confirm(client, auth_headers, {"expected_count": 6})
    assert r.status_code == 202 and isinstance(r.json()["request_id"], int)  # type: ignore[attr-defined]
    taken = state.take_deletion_confirmation()
    assert taken is not None and taken.expected_count == 6 and taken.requested_by == "u-test"


def test_confirm_deletions_without_a_pause_is_409(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    r = confirm(client, auth_headers, {"expected_count": 6})
    assert r.status_code == 409  # type: ignore[attr-defined]
    assert r.json()["error"]["code"] == "rag_nothing_to_confirm"  # type: ignore[attr-defined]
    # an unavailable archive is not a pause: never confirmable
    state.set_worker_status(message_code="archive_unavailable", paused_deletions=None)
    r = confirm(client, auth_headers, {"expected_count": 6})
    assert r.json()["error"]["code"] == "rag_nothing_to_confirm"  # type: ignore[attr-defined]
    assert state.take_deletion_confirmation() is None


def test_confirm_deletions_with_another_count_is_409(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    pause(state, 7)
    r = confirm(client, auth_headers, {"expected_count": 6})
    assert r.status_code == 409  # type: ignore[attr-defined]
    assert r.json()["error"]["code"] == "rag_deletions_changed"  # type: ignore[attr-defined]
    assert state.take_deletion_confirmation() is None


def test_confirm_deletions_twice_is_409(
    client: TestClient, state: StateDB, auth_headers: dict[str, str]
) -> None:
    pause(state, 6)
    assert confirm(client, auth_headers, {"expected_count": 6}).status_code == 202  # type: ignore[attr-defined]
    again = confirm(client, auth_headers, {"expected_count": 6})
    assert again.status_code == 409  # type: ignore[attr-defined]
    assert again.json()["error"]["code"] == "rag_confirm_pending"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "body",
    [
        {"expected_count": 0}, {"expected_count": -3}, {"expected_count": "6"},
        {"expected_count": 6.5}, {"expected_count": True}, {"expected_count": None},
        {"expected_count": 6, "extra": MARKER}, {}, {"expected_count": MARKER},
    ],
)  # fmt: skip
def test_confirm_deletions_invalid_bodies_are_422_without_echo(
    client: TestClient, state: StateDB, auth_headers: dict[str, str], body: dict[str, object]
) -> None:
    pause(state, 6)
    r = confirm(client, auth_headers, body)
    assert r.status_code == 422  # type: ignore[attr-defined]
    assert MARKER not in r.text and r.json()["error"]["code"] == "invalid_request"  # type: ignore[attr-defined]


def test_confirm_deletions_with_unreadable_state_is_503(
    settings: Settings, tmp_path: Path, auth_headers: dict[str, str]
) -> None:
    blocked = tmp_path / "file-not-dir"
    blocked.write_text("x", encoding="utf-8")
    rag = RagSettings(archive_root=tmp_path / "a", index_dir=blocked / "idx")
    c = TestClient(create_app(settings, rag_settings=rag, start_rag_worker=False))
    r = confirm(c, auth_headers, {"expected_count": 6})
    assert r.status_code == 503 and r.json()["error"]["code"] == "rag_unavailable"  # type: ignore[attr-defined]


def test_confirm_deletions_is_logged_without_paths(
    client: TestClient, state: StateDB, auth_headers: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    seed(state, f"C/F/{MARKER}.pdf", "indexed")
    pause(state, 6)
    with caplog.at_level(logging.INFO):
        confirm(client, auth_headers, {"expected_count": 6})
    events = [r for r in caplog.records if r.getMessage() == "rag_deletions_confirm_requested"]
    assert len(events) == 1 and events[0].__dict__["user_id"] == "u-test"
    assert events[0].__dict__["count"] == 6 and events[0].__dict__["outcome"] == "accepted"
    assert MARKER not in " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def test_new_catalogue_entries_are_italian_409() -> None:
    for code in (
        ErrorCode.RAG_NOTHING_TO_CONFIRM, ErrorCode.RAG_DELETIONS_CHANGED,
        ErrorCode.RAG_CONFIRM_PENDING,
    ):  # fmt: skip
        assert CATALOG[code].status == 409
    assert "cancellazioni" in CATALOG[ErrorCode.RAG_DELETIONS_CHANGED].message.lower()

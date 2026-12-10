"""Raw bytes of llw.db, -wal and -shm never contain a sensitive value (ADR 003)."""

import time
import uuid
from pathlib import Path

import pytest

from storage.db import open_db
from storage.field_cipher import FieldCipher
from storage.schema import SENSITIVE_COLUMNS

pytestmark = pytest.mark.anyio


def _contains(raw: bytes, marker: str) -> bool:
    return marker.encode("utf-8") in raw or marker.encode("utf-16-le") in raw


async def test_sensitive_columns_are_not_in_the_files(tmp_path: Path) -> None:
    cipher = FieldCipher(bytes(range(32)))
    path = tmp_path / "llw.db"
    db = open_db(path)
    conn = db.connection
    markers: list[str] = []

    def enc(table: str, column: str, row_id: str) -> bytes:
        marker = f"MARKER-PII-{uuid.uuid4()}"
        markers.append(marker)
        return cipher.encrypt(marker, aad=f"{table}.{column}:{row_id}")

    now = time.time()
    conn.execute("INSERT INTO conversations VALUES ('c1','chat-1','u1',?)", (now,))
    conn.execute(
        "INSERT INTO mappings VALUES ('m1','c1','[PERSONA_1]','PERSONA',?,?)",
        (enc("mappings", "value_enc", "m1"), now),
    )
    conn.execute(
        "INSERT INTO drafts (id, conversation_id, user_id, chat_id, state, payload_enc, "
        "payload_sha256, preview_sha256, entity_counts, manual_added, manual_removed, "
        "unmasked_enc, created_at, expires_at, approved_at, sources_enc) VALUES "
        "('d1','c1','u1','chat-1','pending',?,'h','p','{}',0,0,?,?,?,NULL,?)",
        (
            enc("drafts", "payload_enc", "d1"),
            enc("drafts", "unmasked_enc", "d1"),
            now,
            now + 5,
            enc("drafts", "sources_enc", "d1"),
        ),
    )
    conn.execute(
        "INSERT INTO turns VALUES ('t1','c1',1,'user',?,?)",
        (enc("turns", "content_enc", "t1"), now),
    )
    conn.execute(
        "INSERT INTO audit_log VALUES (1,?,'send','u1',?,'chat-1','d1','p','m','h',?,'{}',0,0,"
        "'ok','',0,0,0.0,'','mac')",
        (now, enc("audit_log", "user_name_enc", "1"), enc("audit_log", "sent_text_enc", "1")),
    )
    expected = sum(len(cols) for cols in SENSITIVE_COLUMNS.values())
    assert len(markers) == expected
    conn.execute("PRAGMA wal_checkpoint(FULL)")
    raw = b"".join(
        p.read_bytes() for p in (path, Path(f"{path}-wal"), Path(f"{path}-shm")) if p.exists()
    )
    for marker in markers:
        if _contains(raw, marker):
            pytest.fail("valore sensibile in chiaro nei file del database")
    db.close()


async def test_store_writes_no_plaintext_to_the_files(tmp_path: Path) -> None:
    from llw_core.cloud.store import MappingRow, NewDraft, Store

    path = tmp_path / "llw.db"
    store = Store(open_db(path), FieldCipher(bytes(range(32))))
    markers = [f"MARKER-PII-{uuid.uuid4()}" for _ in range(5)]
    conv = await store.conversation("chat-1", "u1")
    await store.add_mappings(conv.id, [MappingRow("[PERSONA_1]", "PERSONA", markers[0])])
    await store.create_draft(
        NewDraft(
            draft_id=str(uuid.uuid4()),
            conversation_id=conv.id,
            user_id="u1",
            chat_id="chat-1",
            payload=markers[1].encode(),
            payload_sha256="h",
            preview_sha256="p",
            entity_counts={"PERSONA": 1},
            now=1.0,
            ttl_s=10.0,
            sources_json=markers[4],  # archive sources: a path is a client name (plan 009, D11)
        )
    )
    await store.add_turns(conv.id, [("user", markers[2]), ("assistant", markers[3])], 1.0)
    store.db.connection.execute("PRAGMA wal_checkpoint(FULL)")
    raw = b"".join(
        p.read_bytes() for p in (path, Path(f"{path}-wal"), Path(f"{path}-shm")) if p.exists()
    )
    for marker in markers:
        if _contains(raw, marker):
            pytest.fail("valore sensibile in chiaro nei file del database")

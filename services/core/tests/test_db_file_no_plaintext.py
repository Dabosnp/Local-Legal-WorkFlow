"""Raw bytes of llw.db, -wal and -shm never contain a sensitive value (ADR 003)."""

import time
import uuid
from pathlib import Path

import pytest

from storage.db import open_db
from storage.field_cipher import FieldCipher
from storage.schema import SENSITIVE_COLUMNS


def _contains(raw: bytes, marker: str) -> bool:
    return marker.encode("utf-8") in raw or marker.encode("utf-16-le") in raw


def test_sensitive_columns_are_not_in_the_files(tmp_path: Path) -> None:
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
        "INSERT INTO drafts VALUES "
        "('d1','c1','u1','chat-1','pending',?,'h','p','{}',0,0,?,?,?,NULL)",
        (enc("drafts", "payload_enc", "d1"), enc("drafts", "unmasked_enc", "d1"), now, now + 5),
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

import sqlite3
import uuid
from pathlib import Path

import pytest

from llw_core.audit.chain import AuditLog, AuditRecord, AuditWriteError
from storage.db import Database, open_db
from storage.field_cipher import FieldCipher

KEY = bytes(range(32))


def _log(tmp_path: Path) -> tuple[AuditLog, Database]:
    return AuditLog(FieldCipher(KEY)), open_db(tmp_path / "llw.db")


def _record(event: str = "send", **kw: object) -> AuditRecord:
    base: dict[str, object] = {
        "event": event,
        "user_id": "u1",
        "user_name": "Utente Prova",
        "chat_id": "chat-1",
        "draft_id": "d1",
        "provider": "anthropic",
        "model": "claude-test",
        "payload_sha256": "a" * 64,
        "sent_text": "testo [PERSONA_1]",
        "entity_counts": {"PERSONA": 1},
        "manual_added": 0,
        "manual_removed": 0,
        "outcome": "pending",
    }
    base.update(kw)
    return AuditRecord(**base)  # type: ignore[arg-type]


def _fill(log: AuditLog, db: Database, n: int = 3) -> None:
    for i in range(n):
        log.append(db.connection, _record(draft_id=f"d{i}"), ts=100.0 + i)


def test_chain_verifies_and_links(tmp_path: Path) -> None:
    log, db = _log(tmp_path)
    _fill(log, db)
    result = log.verify(db.connection)
    assert result.ok and result.broken_at is None and result.count == 3
    rows = db.connection.execute("SELECT prev_mac, mac FROM audit_log ORDER BY seq").fetchall()
    assert rows[1][0] == rows[0][1] and rows[2][0] == rows[1][1]
    assert rows[0][0] == "0" * 64


def test_update_and_delete_are_blocked_by_triggers(tmp_path: Path) -> None:
    log, db = _log(tmp_path)
    _fill(log, db)
    with pytest.raises(sqlite3.DatabaseError):
        db.connection.execute("UPDATE audit_log SET outcome='x' WHERE seq=1")
    with pytest.raises(sqlite3.DatabaseError):
        db.connection.execute("DELETE FROM audit_log WHERE seq=1")


@pytest.mark.parametrize("mutation", ["alter", "delete", "swap", "blob"])
def test_tampering_is_detected(tmp_path: Path, mutation: str) -> None:
    log, db = _log(tmp_path)
    _fill(log, db)
    conn = db.connection
    conn.execute("DROP TRIGGER audit_log_no_update")
    conn.execute("DROP TRIGGER audit_log_no_delete")
    if mutation == "alter":
        conn.execute("UPDATE audit_log SET outcome='ok' WHERE seq=2")
        expected = 2
    elif mutation == "delete":
        conn.execute("DELETE FROM audit_log WHERE seq=2")
        expected = 3
    elif mutation == "swap":
        conn.execute("UPDATE audit_log SET seq=99 WHERE seq=2")
        conn.execute("UPDATE audit_log SET seq=2 WHERE seq=3")
        conn.execute("UPDATE audit_log SET seq=3 WHERE seq=99")
        expected = 2
    else:
        conn.execute("UPDATE audit_log SET sent_text_enc=x'00' WHERE seq=1")
        expected = 1
    result = log.verify(conn)
    assert not result.ok and result.broken_at == expected


def test_mac_uses_a_derived_key(tmp_path: Path) -> None:
    log, db = _log(tmp_path)
    _fill(log, db, 1)
    other = AuditLog(FieldCipher(bytes(range(1, 33))))
    assert not other.verify(db.connection).ok


def test_rows_are_decrypted_for_export(tmp_path: Path) -> None:
    log, db = _log(tmp_path)
    marker = f"MARKER-PII-{uuid.uuid4()}"
    log.append(db.connection, _record(sent_text=marker), ts=1.0)
    rows = log.rows(db.connection)
    assert rows[0].sent_text == marker and rows[0].user_name == "Utente Prova"
    assert marker not in repr(rows[0]) and "Utente Prova" not in repr(rows[0])
    raw = db.connection.execute("SELECT sent_text_enc FROM audit_log").fetchone()[0]
    assert marker.encode() not in raw


def test_schema_has_no_mapping_values() -> None:
    from storage.schema import SENSITIVE_COLUMNS

    assert SENSITIVE_COLUMNS["audit_log"] == {"user_name_enc", "sent_text_enc"}


def test_write_failure_is_a_typed_error_without_content(tmp_path: Path) -> None:
    log, db = _log(tmp_path)
    marker = f"MARKER-PII-{uuid.uuid4()}"
    db.connection.execute("PRAGMA query_only=ON")
    with pytest.raises(AuditWriteError) as info:
        log.append(db.connection, _record(sent_text=marker), ts=1.0)
    assert marker not in str(info.value) and marker not in repr(info.value)

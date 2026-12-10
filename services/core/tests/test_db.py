import sqlite3
import uuid
from pathlib import Path

import pytest

from llw_core.audit.chain import AuditLog, AuditRecord
from storage.db import SchemaVersionError, open_db
from storage.field_cipher import FieldCipher
from storage.schema import DDL, SCHEMA_VERSION


def test_pragmas_and_version(tmp_path: Path) -> None:
    db = open_db(tmp_path / "llw.db")
    conn = db.connection
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 2
    db.close()


def test_migration_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "llw.db"
    open_db(path).close()
    db = open_db(path)
    tables = {r[0] for r in db.connection.execute("SELECT name FROM sqlite_master")}
    assert {"conversations", "mappings", "drafts", "turns", "audit_log"} <= tables
    assert db.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    db.close()


def test_newer_schema_refuses_to_start(tmp_path: Path) -> None:
    path = tmp_path / "llw.db"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(SchemaVersionError) as info:
        open_db(path)
    assert str(info.value) == "unsupported database schema version"


def _v1_ddl() -> list[str]:
    """The schema of version 1: the current one without the column added by version 2."""
    out = [d.replace(",\n        sources_enc BLOB", "") for d in DDL]
    assert any("sources_enc" in d for d in DDL) and not any("sources_enc" in d for d in out)
    return out


def _build_v1(path: Path, cipher: FieldCipher, marker: str) -> None:
    """A version 1 database with synthetic rows in every table and a valid audit chain."""
    conn = sqlite3.connect(path, isolation_level=None)
    for statement in _v1_ddl():
        conn.execute(statement)
    conn.execute("PRAGMA user_version = 1")
    conn.execute("INSERT INTO conversations VALUES ('c1','chat-1','u1',1.0)")
    conn.execute(
        "INSERT INTO mappings VALUES ('m1','c1','[PERSONA_1]','PERSONA',?,1.0)",
        (cipher.encrypt(marker, aad="mappings.value:m1"),),
    )
    conn.execute(
        "INSERT INTO drafts VALUES ('d1','c1','u1','chat-1','pending',?,'h','p','{}',0,0,NULL,"
        "1.0,99.0,NULL)",
        (cipher.encrypt("payload", aad="drafts.payload:d1"),),
    )
    conn.execute(
        "INSERT INTO turns VALUES ('t1','c1',1,'user',?,1.0)",
        (cipher.encrypt("turno", aad="turns.content:t1"),),
    )
    log = AuditLog(cipher)
    for i in range(3):
        record = AuditRecord(
            event="send", user_id="u1", user_name="Utente", chat_id="chat-1", draft_id=f"d{i}",
            provider="p", model="m", payload_sha256="a" * 64, sent_text="testo",
            entity_counts={}, manual_added=0, manual_removed=0, outcome="ok",
        )  # fmt: skip
        log.append(conn, record, ts=10.0 + i)
    conn.close()


def test_v1_migrates_to_v2_without_losing_rows_and_the_chain_still_verifies(
    tmp_path: Path,
) -> None:
    cipher = FieldCipher(bytes(range(32)))
    path = tmp_path / "llw.db"
    marker = f"MARKER-PII-{uuid.uuid4()}"
    _build_v1(path, cipher, marker)
    db = open_db(path)
    conn = db.connection
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    counts = {
        t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("conversations", "mappings", "drafts", "turns", "audit_log")
    }
    assert counts == {"conversations": 1, "mappings": 1, "drafts": 1, "turns": 1, "audit_log": 3}
    columns = [r[1] for r in conn.execute("PRAGMA table_info(drafts)")]
    assert columns[-1] == "sources_enc"
    assert conn.execute("SELECT sources_enc FROM drafts").fetchone() == (None,)
    blob = conn.execute("SELECT value_enc FROM mappings").fetchone()[0]
    assert cipher.decrypt(blob, aad="mappings.value:m1") == marker
    result = AuditLog(cipher).verify(conn)
    assert result.ok and result.count == 3
    db.close()
    again = open_db(path)  # a second opening does nothing
    assert again.connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    again.close()


def test_a_failed_migration_leaves_the_v1_file_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import storage.db as db_module

    path = tmp_path / "llw.db"
    _build_v1(path, FieldCipher(bytes(range(32))), "x")
    broken = {2: ("ALTER TABLE drafts ADD COLUMN sources_enc BLOB", "SELECT * FROM missing_table")}
    monkeypatch.setattr(db_module, "MIGRATIONS", broken)
    with pytest.raises(sqlite3.Error):
        open_db(path)
    raw = sqlite3.connect(path)
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 1
    assert "sources_enc" not in [r[1] for r in raw.execute("PRAGMA table_info(drafts)")]
    raw.close()

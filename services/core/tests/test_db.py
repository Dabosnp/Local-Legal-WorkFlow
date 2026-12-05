import sqlite3
from pathlib import Path

import pytest

from storage.db import SchemaVersionError, open_db
from storage.schema import SCHEMA_VERSION


def test_pragmas_and_version(tmp_path: Path) -> None:
    db = open_db(tmp_path / "llw.db")
    conn = db.connection
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 1
    db.close()


def test_migration_is_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "llw.db"
    open_db(path).close()
    db = open_db(path)
    tables = {r[0] for r in db.connection.execute("SELECT name FROM sqlite_master")}
    assert {"conversations", "mappings", "drafts", "turns", "audit_log"} <= tables
    assert db.connection.execute("PRAGMA user_version").fetchone()[0] == 1
    db.close()


def test_newer_schema_refuses_to_start(tmp_path: Path) -> None:
    path = tmp_path / "llw.db"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(SchemaVersionError) as info:
        open_db(path)
    assert str(info.value) == "unsupported database schema version"

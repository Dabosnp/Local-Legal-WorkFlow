"""state.db migration v1 -> v2 (plan 009, step 2; D15, D16, T-36)."""

import sqlite3
import threading
from pathlib import Path

import pytest

from llw_core.rag.state import StateDB

# DDL of plan 008 (user_version 1), frozen here on purpose: a real file in the owner's volume.
V1_DDL = """
CREATE TABLE documents (
    doc_id INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path TEXT NOT NULL UNIQUE,
    cliente TEXT, fascicolo TEXT,
    size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, sha256 TEXT NOT NULL,
    file_type TEXT NOT NULL,
    state TEXT NOT NULL CHECK (
        state IN ('queued','processing','indexed','failed','skipped','deleted')
    ),
    error_code TEXT, attempts INTEGER NOT NULL DEFAULT 0,
    pages INTEGER, chunks INTEGER, ocr INTEGER NOT NULL DEFAULT 0,
    low_text INTEGER NOT NULL DEFAULT 0,
    chunker_version TEXT, embed_digest TEXT,
    first_seen REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX documents_state ON documents(state);
CREATE INDEX documents_sha ON documents(sha256);
CREATE TABLE reindex_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL CHECK (scope IN ('all','folder')),
    rel_prefix TEXT, requested_by TEXT NOT NULL,
    requested_at REAL NOT NULL, taken_at REAL, done_at REAL
);
CREATE TABLE worker_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pid INTEGER, state TEXT NOT NULL, heartbeat_at REAL, last_scan_at REAL, last_scan_ms INTEGER,
    archive_available INTEGER, message_code TEXT
);
INSERT INTO worker_status(id, state) VALUES (1, 'unknown');
CREATE TABLE index_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL, embed_model TEXT NOT NULL, embed_digest TEXT NOT NULL,
    dim INTEGER NOT NULL, chunker_version TEXT NOT NULL
);
"""
STATES = ("queued", "processing", "indexed", "failed", "skipped", "deleted")


def make_v1(path: Path) -> None:
    con = sqlite3.connect(path, isolation_level=None)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("BEGIN;" + V1_DDL + "PRAGMA user_version=1;COMMIT;")
    for i, state in enumerate(STATES):
        con.execute(
            "INSERT INTO documents(rel_path, cliente, fascicolo, size, mtime_ns, sha256, "
            "file_type, state, first_seen, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (f"Cliente {i}/atto {i}.pdf", f"Cliente {i}", "2026-01", 10 + i, i, "0" * 64, "pdf",
             state, 1.0, 2.0),
        )  # fmt: skip
    con.execute(
        "INSERT INTO reindex_requests(scope, requested_by, requested_at) VALUES ('all','u',1)"
    )
    con.execute(
        "INSERT INTO index_meta VALUES (1, 1, 'bge-m3:567m', 'sha256:" + "a" * 64 + "', 1024, 'c1')"
    )
    con.execute("UPDATE worker_status SET state='idle', pid=7, archive_available=1")
    con.close()


def version(path: Path) -> int:
    con = sqlite3.connect(path)
    try:
        return int(con.execute("PRAGMA user_version").fetchone()[0])
    finally:
        con.close()


def test_v1_file_migrates_without_losing_rows(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    make_v1(path)
    db = StateDB(path, index_dir=tmp_path)
    assert version(path) == 2
    assert [r.state for r in db.all_documents()] == list(STATES)
    assert db.get_by_path("Cliente 2/atto 2.pdf") is not None
    meta = db.get_index_meta()
    assert meta is not None and meta.chunker_version == "c1" and meta.dim == 1024
    status = db.get_worker_status()
    assert status.state == "idle" and status.pid == 7 and status.paused_deletions is None
    assert db.connection.execute("select count(*) from reindex_requests").fetchone()[0] == 1
    assert db.has_pending_deletion_confirmation() is False
    names = {
        r[0] for r in db.connection.execute("select name from sqlite_master where type='table'")
    }
    assert "deletion_confirmations" in names


def test_second_open_does_nothing(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    make_v1(path)
    StateDB(path, index_dir=tmp_path).close()
    db = StateDB(path, index_dir=tmp_path)
    assert version(path) == 2
    assert len(db.all_documents()) == len(STATES)


def test_new_file_is_v2_directly(tmp_path: Path) -> None:
    StateDB(tmp_path / "state.db", index_dir=tmp_path).close()
    assert version(tmp_path / "state.db") == 2


def test_newer_version_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    make_v1(path)
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version=3")
    con.close()
    with pytest.raises(RuntimeError):
        StateDB(path, index_dir=tmp_path)


def test_concurrent_opens_do_not_corrupt_the_schema(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    make_v1(path)
    errors: list[BaseException] = []

    def open_it() -> None:
        try:
            StateDB(path, index_dir=tmp_path).close()
        except BaseException as exc:  # noqa: BLE001 - collected and re-checked below
            errors.append(exc)

    threads = [threading.Thread(target=open_it) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert version(path) == 2
    con = sqlite3.connect(path)
    cols = [r[1] for r in con.execute("PRAGMA table_info(worker_status)")]
    assert cols.count("paused_deletions") == 1
    assert con.execute("select count(*) from documents").fetchone()[0] == len(STATES)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

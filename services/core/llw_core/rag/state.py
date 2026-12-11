"""Ingestion state in SQLite (plan 008, step 4, D4): ``state.db`` in the index volume.

The worker is the only writer of documents and status; the API adds only ``reindex_requests``.
Records never expose paths in ``repr`` (paths contain client names, INV-5).
"""

import sqlite3
import time
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from llw_core.rag.errors import DocError
from llw_core.rag.fsguard import ensure_within

SCHEMA_VERSION = 2
MAX_ATTEMPTS = 3
STATES = ("queued", "processing", "indexed", "failed", "skipped", "deleted")
_ALLOWED: dict[str, set[str]] = {
    "queued": {"processing", "deleted", "skipped"},
    "processing": {"indexed", "failed", "queued", "skipped", "deleted"},
    "indexed": {"queued", "deleted"},
    "failed": {"queued", "deleted"},
    "skipped": {"queued", "deleted"},
    "deleted": {"queued"},
}
_UPDATABLE = {
    "rel_path", "cliente", "fascicolo", "size", "mtime_ns", "sha256", "file_type", "pages",
    "chunks", "ocr", "low_text", "chunker_version", "embed_digest", "error_code", "attempts",
}  # fmt: skip

_DDL_V1 = """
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

# Incremental migrations (plan 009, D16): ``_MIGRATIONS[n]`` takes the file from n-1 to n.
# Never edit an old entry: real files in the owner's volume have already gone through it.
_DDL_V2 = """
ALTER TABLE worker_status ADD COLUMN paused_deletions INTEGER;
CREATE TABLE deletion_confirmations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expected_count INTEGER NOT NULL CHECK (expected_count >= 1),
    requested_by TEXT NOT NULL, requested_at REAL NOT NULL, taken_at REAL,
    outcome TEXT CHECK (outcome IS NULL OR outcome IN ('applied','stale','not_paused'))
);
"""
_MIGRATIONS: dict[int, str] = {1: _DDL_V1, 2: _DDL_V2}
DELETION_OUTCOMES = ("applied", "stale", "not_paused")


class InvalidTransitionError(Exception):
    pass


@dataclass(frozen=True)
class DocRecord:
    doc_id: int
    rel_path: str = field(repr=False)
    cliente: str | None = field(repr=False)
    fascicolo: str | None = field(repr=False)
    size: int
    mtime_ns: int
    sha256: str
    file_type: str
    state: str
    error_code: str | None
    attempts: int
    pages: int | None
    chunks: int | None
    ocr: bool
    low_text: bool
    chunker_version: str | None
    embed_digest: str | None
    first_seen: float
    updated_at: float


@dataclass(frozen=True)
class ReindexRequest:
    id: int
    scope: str
    rel_prefix: str | None = field(repr=False)
    requested_by: str
    requested_at: float


@dataclass(frozen=True)
class WorkerStatus:
    pid: int | None
    state: str
    heartbeat_at: float | None
    last_scan_at: float | None
    last_scan_ms: int | None
    archive_available: bool | None
    message_code: str | None
    paused_deletions: int | None = None


@dataclass(frozen=True)
class DeletionConfirmation:
    id: int
    expected_count: int
    requested_by: str = field(repr=False)
    requested_at: float
    outcome: str | None = None


@dataclass(frozen=True)
class IndexMeta:
    schema_version: int
    embed_model: str
    embed_digest: str
    dim: int
    chunker_version: str


def _record(row: sqlite3.Row) -> DocRecord:
    return DocRecord(
        doc_id=row["doc_id"], rel_path=row["rel_path"], cliente=row["cliente"],
        fascicolo=row["fascicolo"], size=row["size"], mtime_ns=row["mtime_ns"],
        sha256=row["sha256"], file_type=row["file_type"], state=row["state"],
        error_code=row["error_code"], attempts=row["attempts"], pages=row["pages"],
        chunks=row["chunks"], ocr=bool(row["ocr"]), low_text=bool(row["low_text"]),
        chunker_version=row["chunker_version"], embed_digest=row["embed_digest"],
        first_seen=row["first_seen"], updated_at=row["updated_at"],
    )  # fmt: skip


class StateDB:
    schema_version = SCHEMA_VERSION

    def __init__(self, path: Path, index_dir: Path, read_only: bool = False) -> None:
        self._path = ensure_within(path, index_dir)
        self._read_only = read_only
        if read_only:
            # Private measurement on a read-only mount (plan 010, step 12): an immutable URI needs
            # no WAL, no -shm and no write; nothing is created, migrated or locked.
            self.connection = sqlite3.connect(self._immutable_uri(), uri=True, timeout=10)
            self.connection.row_factory = sqlite3.Row
            version = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
            if version != SCHEMA_VERSION:
                raise RuntimeError("unsupported state schema version")
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _immutable_uri(self) -> str:
        return f"{self._path.resolve().as_uri()}?mode=ro&immutable=1"

    def _migrate(self) -> None:
        """Apply the missing migrations in one ``BEGIN IMMEDIATE`` transaction.

        The version is read inside the lock, so the worker and the API opening the file at the
        same time cannot both migrate it.
        """
        con = self.connection
        if int(con.execute("PRAGMA user_version").fetchone()[0]) == SCHEMA_VERSION:
            return  # common case: no write lock needed to open an up-to-date file
        con.execute("BEGIN IMMEDIATE")
        try:
            version = int(con.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION or version < 0:
                raise RuntimeError("unsupported state schema version")
            for target in range(version + 1, SCHEMA_VERSION + 1):
                for statement in _MIGRATIONS[target].split(";"):
                    if statement.strip():
                        con.execute(statement)
            if version != SCHEMA_VERSION:
                con.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.connection.close()

    # documents -----------------------------------------------------------------------------

    def add_document(
        self, *, rel_path: str, cliente: str | None, fascicolo: str | None, size: int,
        mtime_ns: int, sha256: str, file_type: str, state: str = "queued",
        error_code: str | None = None,
    ) -> DocRecord:  # fmt: skip
        now = time.time()
        cur = self.connection.execute(
            "INSERT INTO documents(rel_path, cliente, fascicolo, size, mtime_ns, sha256, "
            "file_type, state, error_code, first_seen, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (rel_path, cliente, fascicolo, size, mtime_ns, sha256, file_type, state, error_code,
             now, now),
        )  # fmt: skip
        record = self.get(int(cur.lastrowid or 0))
        assert record is not None
        return record

    def get(self, doc_id: int) -> DocRecord | None:
        row = self.connection.execute(
            "SELECT * FROM documents WHERE doc_id=?", (doc_id,)
        ).fetchone()
        return _record(row) if row else None

    def get_by_path(self, rel_path: str) -> DocRecord | None:
        row = self.connection.execute(
            "SELECT * FROM documents WHERE rel_path=?", (rel_path,)
        ).fetchone()
        return _record(row) if row else None

    def all_documents(self) -> list[DocRecord]:
        rows = self.connection.execute("SELECT * FROM documents ORDER BY doc_id").fetchall()
        return [_record(r) for r in rows]

    def find_by_sha(self, sha256: str) -> list[DocRecord]:
        rows = self.connection.execute(
            "SELECT * FROM documents WHERE sha256=? ORDER BY doc_id", (sha256,)
        ).fetchall()
        return [_record(r) for r in rows]

    def update_fields(self, doc_id: int, **fields: Any) -> None:
        if not fields or set(fields) - _UPDATABLE:
            raise ValueError("field not updatable")
        columns = ", ".join(f"{name}=?" for name in fields)
        self.connection.execute(
            f"UPDATE documents SET {columns}, updated_at=? WHERE doc_id=?",  # noqa: S608
            (*fields.values(), time.time(), doc_id),
        )

    def transition(self, doc_id: int, new_state: str, error_code: str | None = None) -> None:
        if new_state not in STATES:
            raise InvalidTransitionError
        record = self.get(doc_id)
        if record is None or new_state not in _ALLOWED[record.state]:
            raise InvalidTransitionError
        if error_code is not None:
            DocError(error_code)  # ValueError when not catalogued
        code = error_code if new_state in ("failed", "skipped") else None
        self.connection.execute(
            "UPDATE documents SET state=?, error_code=?, updated_at=? WHERE doc_id=?",
            (new_state, code, time.time(), doc_id),
        )

    def claim_next(self, exclude: Collection[int] = ()) -> DocRecord | None:
        marks = ",".join("?" for _ in exclude)
        row = self.connection.execute(
            "SELECT doc_id FROM documents WHERE state='queued'"
            + (f" AND doc_id NOT IN ({marks})" if exclude else "")  # noqa: S608
            + " ORDER BY updated_at, doc_id LIMIT 1",
            tuple(exclude),
        ).fetchone()
        if row is None:
            return None
        self.transition(int(row["doc_id"]), "processing")
        return self.get(int(row["doc_id"]))

    def recover_processing(self) -> int:
        """After a restart: processing -> queued with attempts+1; too many attempts -> failed."""
        rows = self.connection.execute(
            "SELECT doc_id, attempts FROM documents WHERE state='processing'"
        ).fetchall()
        for row in rows:
            attempts = int(row["attempts"]) + 1
            self.update_fields(int(row["doc_id"]), attempts=attempts)
            if attempts >= MAX_ATTEMPTS:
                self.transition(int(row["doc_id"]), "failed", DocError.CONVERSION_FAILED.value)
            else:
                self.transition(int(row["doc_id"]), "queued")
        return len(rows)

    def counts(self) -> dict[str, int]:
        out = dict.fromkeys(STATES, 0)
        for row in self.connection.execute(
            "SELECT state, COUNT(*) AS n FROM documents GROUP BY state"
        ):
            out[row["state"]] = int(row["n"])
        out["low_text"] = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM documents WHERE low_text=1 AND state='indexed'"
            ).fetchone()[0]
        )
        return out

    def list_by_state(self, state: str, limit: int, offset: int) -> list[DocRecord]:
        rows = self.connection.execute(
            "SELECT * FROM documents WHERE state=? ORDER BY doc_id LIMIT ? OFFSET ?",
            (state, limit, offset),
        ).fetchall()
        return [_record(r) for r in rows]

    def list_low_text(self, limit: int, offset: int) -> list[DocRecord]:
        rows = self.connection.execute(
            "SELECT * FROM documents WHERE low_text=1 AND state='indexed' "
            "ORDER BY doc_id LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [_record(r) for r in rows]

    # reindex requests ----------------------------------------------------------------------

    def add_reindex_request(self, scope: str, rel_prefix: str | None, requested_by: str) -> int:
        cur = self.connection.execute(
            "INSERT INTO reindex_requests(scope, rel_prefix, requested_by, requested_at) "
            "VALUES (?,?,?,?)",
            (scope, rel_prefix, requested_by, time.time()),
        )
        return int(cur.lastrowid or 0)

    def has_pending_reindex(self, scope: str, rel_prefix: str | None) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM reindex_requests WHERE done_at IS NULL AND scope=? AND "
            "COALESCE(rel_prefix,'')=COALESCE(?,'') LIMIT 1",
            (scope, rel_prefix),
        ).fetchone()
        return row is not None

    def take_reindex_requests(self) -> list[ReindexRequest]:
        """Take every new request; ``done_at`` is set at once because the worker only requeues
        the documents (the queue then does the work): a request is "pending" until taken."""
        rows = self.connection.execute(
            "SELECT * FROM reindex_requests WHERE taken_at IS NULL ORDER BY id"
        ).fetchall()
        now = time.time()
        for row in rows:
            self.connection.execute(
                "UPDATE reindex_requests SET taken_at=?, done_at=? WHERE id=?",
                (now, now, row["id"]),
            )
        return [
            ReindexRequest(
                r["id"], r["scope"], r["rel_prefix"], r["requested_by"], r["requested_at"]
            )
            for r in rows
        ]

    # deletion confirmations (T-36) ---------------------------------------------------------

    def add_deletion_confirmation(self, expected_count: int, requested_by: str) -> int:
        if expected_count < 1:
            raise ValueError("expected_count must be positive")
        cur = self.connection.execute(
            "INSERT INTO deletion_confirmations(expected_count, requested_by, requested_at) "
            "VALUES (?,?,?)",
            (expected_count, requested_by, time.time()),
        )
        return int(cur.lastrowid or 0)

    def has_pending_deletion_confirmation(self) -> bool:
        """True from the request until the worker has recorded an outcome."""
        row = self.connection.execute(
            "SELECT 1 FROM deletion_confirmations WHERE outcome IS NULL LIMIT 1"
        ).fetchone()
        return row is not None

    def take_deletion_confirmation(self) -> DeletionConfirmation | None:
        """The oldest confirmation not taken yet, marked as taken: it is used once only."""
        row = self.connection.execute(
            "SELECT * FROM deletion_confirmations WHERE taken_at IS NULL ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        self.connection.execute(
            "UPDATE deletion_confirmations SET taken_at=? WHERE id=?", (time.time(), row["id"])
        )
        return DeletionConfirmation(
            row["id"], row["expected_count"], row["requested_by"], row["requested_at"], None
        )

    def abandon_taken_confirmations(self) -> int:
        """After a crash: a confirmation taken but never finished is closed as ``stale``."""
        cur = self.connection.execute(
            "UPDATE deletion_confirmations SET outcome='stale' "
            "WHERE taken_at IS NOT NULL AND outcome IS NULL"
        )
        return cur.rowcount

    def finish_deletion_confirmation(self, confirmation_id: int, outcome: str) -> None:
        if outcome not in DELETION_OUTCOMES:
            raise ValueError("unknown outcome")
        self.connection.execute(
            "UPDATE deletion_confirmations SET outcome=? WHERE id=?", (outcome, confirmation_id)
        )

    def latest_deletion_confirmation(self) -> DeletionConfirmation | None:
        row = self.connection.execute(
            "SELECT * FROM deletion_confirmations ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return DeletionConfirmation(
            row["id"], row["expected_count"], row["requested_by"], row["requested_at"],
            row["outcome"],
        )  # fmt: skip

    # worker status and index meta ----------------------------------------------------------

    def set_worker_status(self, **fields: Any) -> None:
        allowed = {
            "pid", "state", "heartbeat_at", "last_scan_at", "last_scan_ms", "archive_available",
            "message_code", "paused_deletions",
        }  # fmt: skip
        if not fields or set(fields) - allowed:
            raise ValueError("field not updatable")
        columns = ", ".join(f"{name}=?" for name in fields)
        self.connection.execute(
            f"UPDATE worker_status SET {columns} WHERE id=1",  # noqa: S608
            tuple(int(v) if isinstance(v, bool) else v for v in fields.values()),
        )

    def get_worker_status(self) -> WorkerStatus:
        row = self.connection.execute("SELECT * FROM worker_status WHERE id=1").fetchone()
        available = row["archive_available"]
        return WorkerStatus(
            pid=row["pid"], state=row["state"], heartbeat_at=row["heartbeat_at"],
            last_scan_at=row["last_scan_at"], last_scan_ms=row["last_scan_ms"],
            archive_available=None if available is None else bool(available),
            message_code=row["message_code"], paused_deletions=row["paused_deletions"],
        )  # fmt: skip

    def get_index_meta(self) -> IndexMeta | None:
        # A short-lived connection of its own: the API reads this from worker threads (the index
        # searches run off the event loop) and a sqlite3 connection is bound to its thread.
        if self._read_only:
            reader = sqlite3.connect(self._immutable_uri(), uri=True, timeout=10)
        else:
            reader = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        try:
            reader.row_factory = sqlite3.Row
            row = reader.execute("SELECT * FROM index_meta WHERE id=1").fetchone()
        finally:
            reader.close()
        if row is None:
            return None
        return IndexMeta(
            row["schema_version"], row["embed_model"], row["embed_digest"], row["dim"],
            row["chunker_version"],
        )  # fmt: skip

    def indexed_paths(self) -> list[tuple[int, str]]:
        """``(doc_id, rel_path)`` of the indexed documents (plan 010, D3, D8).

        Read-only connection of its own, like ``get_index_meta``: nothing is written or migrated.
        Paths are client names: callers must never log them (INV-5).
        """
        uri = (
            self._immutable_uri() if self._read_only else f"{self._path.resolve().as_uri()}?mode=ro"
        )
        reader = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            rows = reader.execute(
                "SELECT doc_id, rel_path FROM documents WHERE state='indexed' ORDER BY doc_id"
            ).fetchall()
        finally:
            reader.close()
        return [(int(doc_id), str(rel)) for doc_id, rel in rows]

    def set_index_meta(
        self, *, embed_model: str, embed_digest: str, dim: int, chunker_version: str
    ) -> None:
        self.connection.execute(
            "INSERT INTO index_meta(id, schema_version, embed_model, embed_digest, dim, "
            "chunker_version) VALUES (1,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "schema_version=excluded.schema_version, embed_model=excluded.embed_model, "
            "embed_digest=excluded.embed_digest, dim=excluded.dim, "
            "chunker_version=excluded.chunker_version",
            (SCHEMA_VERSION, embed_model, embed_digest, dim, chunker_version),
        )


class WorkerLock:
    """Single-writer lock: an exclusive SQLite transaction held for the life of the worker."""

    def __init__(self, index_dir: Path) -> None:
        self._connection = sqlite3.connect(
            ensure_within(index_dir / "worker.lock.db", index_dir), timeout=0, isolation_level=None
        )
        self._held = False

    def acquire(self) -> bool:
        try:
            self._connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            return False
        self._held = True
        return True

    def release(self) -> None:
        if self._held:
            self._connection.execute("ROLLBACK")
            self._held = False
        self._connection.close()

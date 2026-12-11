"""Ingestion state in SQLite (plan 008, step 4, D4)."""

import sqlite3
from pathlib import Path

import pytest

from llw_core.rag.state import MAX_ATTEMPTS, DocRecord, InvalidTransitionError, StateDB


@pytest.fixture
def db(tmp_path: Path) -> StateDB:
    return StateDB(tmp_path / "state.db", index_dir=tmp_path)


def add(db: StateDB, name: str = "a.pdf") -> DocRecord:
    return db.add_document(
        rel_path=name, cliente="C", fascicolo="F", size=10, mtime_ns=5, sha256="0" * 64,
        file_type="pdf",
    )  # fmt: skip


def test_pragmas_and_version(db: StateDB, tmp_path: Path) -> None:
    con = sqlite3.connect(tmp_path / "state.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert con.execute("PRAGMA user_version").fetchone()[0] == db.schema_version
    assert db.connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    names = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"documents", "reindex_requests", "worker_status", "index_meta"} <= names


def test_reopen_keeps_data(tmp_path: Path) -> None:
    first = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    add(first)
    first.close()
    second = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    assert second.get_by_path("a.pdf") is not None


def test_path_must_be_under_index_dir(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        StateDB(Path("/archive/state.db"), index_dir=tmp_path)
    with pytest.raises(ValueError):
        StateDB(tmp_path / ".." / "state.db", index_dir=tmp_path)


def test_rel_path_unique(db: StateDB) -> None:
    add(db)
    with pytest.raises(sqlite3.IntegrityError):
        add(db)


def test_state_check_constraint(db: StateDB) -> None:
    record = add(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.connection.execute("update documents set state='bogus' where doc_id=?", (record.doc_id,))


def test_allowed_transitions(db: StateDB) -> None:
    r = add(db)
    assert r.state == "queued"
    db.transition(r.doc_id, "processing")
    db.transition(r.doc_id, "indexed")
    db.transition(r.doc_id, "queued")  # modified or reindex
    db.transition(r.doc_id, "processing")
    db.transition(r.doc_id, "failed", error_code="corrupted")
    got = db.get(r.doc_id)
    assert got is not None and got.state == "failed" and got.error_code == "corrupted"


def test_forbidden_transitions(db: StateDB) -> None:
    r = add(db)
    with pytest.raises(InvalidTransitionError):
        db.transition(r.doc_id, "indexed")  # queued -> indexed skips processing
    with pytest.raises(InvalidTransitionError):
        db.transition(r.doc_id, "bogus")


def test_error_code_must_be_catalogued(db: StateDB) -> None:
    r = add(db)
    db.transition(r.doc_id, "processing")
    with pytest.raises(ValueError):
        db.transition(r.doc_id, "failed", error_code="free text message")


def test_recover_processing_counts_attempts_then_fails(db: StateDB) -> None:
    r = add(db)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        db.transition(r.doc_id, "processing")
        db.recover_processing()
        got = db.get(r.doc_id)
        assert got is not None
        assert got.attempts == attempt
        assert got.state == ("queued" if attempt < MAX_ATTEMPTS else "failed")


def test_claim_next_takes_oldest_queued(db: StateDB) -> None:
    first, second = add(db, "a.pdf"), add(db, "b.pdf")
    claimed = db.claim_next()
    assert claimed is not None and claimed.doc_id == first.doc_id and claimed.state == "processing"
    assert db.claim_next() is not None  # second
    assert db.claim_next() is None
    assert second.doc_id != first.doc_id


def test_counts_and_listings(db: StateDB) -> None:
    a, b = add(db, "a.pdf"), add(db, "b.pdf")
    db.transition(a.doc_id, "processing")
    db.transition(a.doc_id, "indexed")
    db.update_fields(a.doc_id, low_text=1, pages=3, chunks=4)
    db.transition(b.doc_id, "processing")
    db.transition(b.doc_id, "failed", error_code="encrypted")
    counts = db.counts()
    assert counts["indexed"] == 1 and counts["failed"] == 1 and counts["low_text"] == 1
    assert [r.rel_path for r in db.list_by_state("failed", limit=10, offset=0)] == ["b.pdf"]
    assert [r.rel_path for r in db.list_low_text(limit=10, offset=0)] == ["a.pdf"]


def test_update_fields_whitelist(db: StateDB) -> None:
    r = add(db)
    with pytest.raises(ValueError):
        db.update_fields(r.doc_id, state="indexed")
    with pytest.raises(ValueError):
        db.update_fields(r.doc_id, nonexistent=1)


def test_reindex_requests(db: StateDB) -> None:
    rid = db.add_reindex_request("all", None, "u-1")
    assert db.has_pending_reindex("all", None)
    assert not db.has_pending_reindex("folder", "X")
    taken = db.take_reindex_requests()
    assert [t.id for t in taken] == [rid]
    assert db.take_reindex_requests() == []  # taken once only
    assert not db.has_pending_reindex("all", None)


def test_worker_status_single_row(db: StateDB) -> None:
    assert db.get_worker_status().state == "unknown"
    db.set_worker_status(pid=10, state="idle", message_code=None, archive_available=True)
    db.set_worker_status(state="scanning")
    status = db.get_worker_status()
    assert status.pid == 10 and status.state == "scanning" and status.archive_available is True
    assert db.connection.execute("select count(*) from worker_status").fetchone()[0] == 1


def test_index_meta(db: StateDB) -> None:
    assert db.get_index_meta() is None
    db.set_index_meta(embed_model="bge-m3:567m", embed_digest="sha256:" + "a" * 64, dim=1024,
                      chunker_version="c1")  # fmt: skip
    meta = db.get_index_meta()
    assert meta is not None and meta.dim == 1024 and meta.chunker_version == "c1"


def test_repr_has_no_path(db: StateDB) -> None:
    r = add(db, "Cliente Segreto/doc riservato.pdf")
    text = repr(r) + str(r)
    if "Segreto" in text or "riservato" in text:
        pytest.fail("path in repr")


# deletion confirmations (plan 009, step 2; D15, T-36) ------------------------------------------


def test_deletion_confirmation_lifecycle(db: StateDB) -> None:
    assert db.has_pending_deletion_confirmation() is False
    assert db.take_deletion_confirmation() is None
    cid = db.add_deletion_confirmation(expected_count=7, requested_by="u-1")
    assert db.has_pending_deletion_confirmation() is True
    taken = db.take_deletion_confirmation()
    assert taken is not None and taken.id == cid and taken.expected_count == 7
    assert taken.requested_by == "u-1"
    assert db.take_deletion_confirmation() is None  # taken once only
    assert db.has_pending_deletion_confirmation() is True  # until finished
    db.finish_deletion_confirmation(cid, "applied")
    assert db.has_pending_deletion_confirmation() is False
    latest = db.latest_deletion_confirmation()
    assert latest is not None and latest.id == cid and latest.outcome == "applied"


def test_deletion_confirmation_outcome_is_checked(db: StateDB) -> None:
    cid = db.add_deletion_confirmation(expected_count=1, requested_by="u")
    with pytest.raises(ValueError):
        db.finish_deletion_confirmation(cid, "bogus")
    with pytest.raises(sqlite3.IntegrityError):
        db.connection.execute("update deletion_confirmations set outcome='bogus'")


def test_deletion_confirmation_count_must_be_positive(db: StateDB) -> None:
    with pytest.raises(ValueError):
        db.add_deletion_confirmation(expected_count=0, requested_by="u")


def test_paused_deletions_in_worker_status(db: StateDB) -> None:
    assert db.get_worker_status().paused_deletions is None
    db.set_worker_status(paused_deletions=12)
    assert db.get_worker_status().paused_deletions == 12
    db.set_worker_status(paused_deletions=None)
    assert db.get_worker_status().paused_deletions is None


def test_deletion_confirmation_repr_has_no_user(db: StateDB) -> None:
    db.add_deletion_confirmation(expected_count=3, requested_by="MARKER-USER")
    taken = db.take_deletion_confirmation()
    assert taken is not None
    if "MARKER-USER" in repr(taken):
        pytest.fail("user in repr")


def test_taken_but_unfinished_confirmations_are_abandoned(db: StateDB) -> None:
    db.add_deletion_confirmation(expected_count=4, requested_by="u")
    assert db.abandon_taken_confirmations() == 0  # not taken yet: still waiting
    assert db.take_deletion_confirmation() is not None
    assert db.abandon_taken_confirmations() == 1  # the worker died before finishing
    latest = db.latest_deletion_confirmation()
    assert latest is not None and latest.outcome == "stale"
    assert db.has_pending_deletion_confirmation() is False


# --- read-only opening for the private measurement (plan 010, step 12) ---------------------------


def test_read_only_state_reads_without_writing_or_migrating(db: StateDB, tmp_path: Path) -> None:
    doc = add(db)
    db.connection.execute("UPDATE documents SET state='indexed' WHERE doc_id=?", (doc.doc_id,))
    db.close()
    before = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    ro = StateDB(tmp_path / "state.db", index_dir=tmp_path, read_only=True)
    assert ro.indexed_paths() == [(doc.doc_id, "a.pdf")]
    assert ro.get_index_meta() is None
    with pytest.raises(sqlite3.OperationalError):
        ro.connection.execute("DELETE FROM documents")  # immutable: nothing can be written
    ro.close()
    after = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert before == after


def test_read_only_state_refuses_an_unknown_schema_and_a_missing_file(tmp_path: Path) -> None:
    con = sqlite3.connect(tmp_path / "state.db")
    con.execute("PRAGMA user_version=999")
    con.close()
    with pytest.raises(RuntimeError):
        StateDB(tmp_path / "state.db", index_dir=tmp_path, read_only=True)
    with pytest.raises((RuntimeError, sqlite3.OperationalError)):
        StateDB(tmp_path / "missing.db", index_dir=tmp_path, read_only=True)
    assert not (tmp_path / "missing.db").exists()  # nothing is created

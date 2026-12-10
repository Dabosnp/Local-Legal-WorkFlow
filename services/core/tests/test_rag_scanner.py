"""Incremental scanner (plan 008, step 5): states, renames, guard, metadata, read-only."""

import builtins
import hashlib
import logging
import os
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from llw_core.rag.paths import PatternError, compile_pattern, normalize_rel
from llw_core.rag.scanner import Scanner
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "archive"
    path.mkdir()
    return path


@pytest.fixture
def state(tmp_path: Path) -> StateDB:
    return StateDB(tmp_path / "idx" / "state.db", index_dir=tmp_path / "idx")


def make_scanner(
    root: Path, state: StateDB, window: int = 0, hash_file: Callable[[Path], str] | None = None
) -> Scanner:
    settings = RagSettings(archive_root=root, stability_window_s=window)
    if hash_file is None:
        return Scanner(settings, state)
    return Scanner(settings, state, hash_file=hash_file)


def write(root: Path, rel: str, data: bytes = b"x", age_s: int = 3600) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    old = path.stat().st_mtime - age_s
    os.utime(path, (old, old))
    return path


def test_first_scan_queues_supported_and_skips_others(root: Path, state: StateDB) -> None:
    write(root, "C/F/a.pdf")
    write(root, "C/F/b.DOCX", b"y")
    write(root, "C/F/old.doc")
    result = make_scanner(root, state).scan()
    assert result.outcome == "ok" and result.queued == 2 and result.skipped == 1
    doc = state.get_by_path("C/F/old.doc")
    assert doc is not None and doc.state == "skipped" and doc.error_code == "unsupported"
    assert state.get_by_path("C/F/a.pdf").state == "queued"  # type: ignore[union-attr]


def test_hidden_and_temporary_files_are_ignored(root: Path, state: StateDB) -> None:
    for name in ("~$a.docx", ".~lock.a.docx#", "Thumbs.db", "desktop.ini", ".hidden.pdf"):
        write(root, f"C/F/{name}")
    write(root, ".git/x.pdf")
    result = make_scanner(root, state).scan()
    assert state.all_documents() == [] and result.queued == 0 and result.skipped == 0


def test_unchanged_files_are_not_rehashed(root: Path, state: StateDB) -> None:
    write(root, "C/F/a.pdf")
    calls: list[Path] = []

    def spy(path: Path) -> str:
        calls.append(path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    scanner = make_scanner(root, state, hash_file=spy)
    scanner.scan()
    first = len(calls)
    result = scanner.scan()
    assert len(calls) == first and result.unchanged == 1 and result.queued == 0


def test_mtime_change_with_same_content_updates_only_mtime(root: Path, state: StateDB) -> None:
    path = write(root, "C/F/a.pdf")
    scanner = make_scanner(root, state)
    scanner.scan()
    doc = state.get_by_path("C/F/a.pdf")
    assert doc is not None
    state.transition(doc.doc_id, "processing")
    state.transition(doc.doc_id, "indexed")
    new = path.stat().st_mtime - 10
    os.utime(path, (new, new))
    result = scanner.scan()
    after = state.get_by_path("C/F/a.pdf")
    assert after is not None and after.state == "indexed" and result.queued == 0
    assert after.mtime_ns != doc.mtime_ns


def test_changed_content_is_requeued(root: Path, state: StateDB) -> None:
    path = write(root, "C/F/a.pdf")
    scanner = make_scanner(root, state)
    scanner.scan()
    doc = state.get_by_path("C/F/a.pdf")
    assert doc is not None
    state.transition(doc.doc_id, "processing")
    state.transition(doc.doc_id, "indexed")
    path.write_bytes(b"changed content")
    result = scanner.scan()
    after = state.get_by_path("C/F/a.pdf")
    assert after is not None and after.state == "queued" and result.queued == 1
    assert after.sha256 != doc.sha256 and after.doc_id == doc.doc_id


def test_files_still_being_written_wait_for_the_next_round(root: Path, state: StateDB) -> None:
    write(root, "C/F/new.pdf", age_s=1)
    scanner = make_scanner(root, state, window=30)
    result = scanner.scan()
    assert state.get_by_path("C/F/new.pdf") is None and result.pending == 1
    old = (root / "C/F/new.pdf").stat().st_mtime - 100
    os.utime(root / "C/F/new.pdf", (old, old))
    assert scanner.scan().queued == 1


def test_rename_and_move_keep_the_document(root: Path, state: StateDB) -> None:
    write(root, "C/F/a.pdf", b"same bytes")
    scanner = make_scanner(root, state)
    scanner.scan()
    doc = state.get_by_path("C/F/a.pdf")
    assert doc is not None
    state.transition(doc.doc_id, "processing")
    state.transition(doc.doc_id, "indexed")
    (root / "C/G").mkdir()
    os.replace(root / "C/F/a.pdf", root / "C/G/b.pdf")
    result = scanner.scan()
    moved = state.get_by_path("C/G/b.pdf")
    assert moved is not None and moved.doc_id == doc.doc_id and moved.state == "indexed"
    assert moved.fascicolo == "G" and result.renamed == 1 and result.queued == 0
    assert state.get_by_path("C/F/a.pdf") is None


def test_case_only_rename_is_a_rename(root: Path, state: StateDB) -> None:
    write(root, "C/F/Doc.pdf", b"q")
    scanner = make_scanner(root, state)
    scanner.scan()
    os.replace(root / "C/F/Doc.pdf", root / "C/F/doc2.pdf")
    os.replace(root / "C/F/doc2.pdf", root / "C/F/doc.pdf")
    result = scanner.scan()
    assert result.renamed == 1 and len(state.all_documents()) == 1


def test_identical_copies_are_distinct_documents(root: Path, state: StateDB) -> None:
    write(root, "C/F/a.pdf", b"same")
    write(root, "C/G/a.pdf", b"same")
    make_scanner(root, state).scan()
    assert len(state.all_documents()) == 2


def test_deleted_file_is_marked_deleted(root: Path, state: StateDB) -> None:
    for name in ("a", "b", "c", "d", "e", "f"):
        write(root, f"C/F/{name}.pdf", name.encode())
    scanner = make_scanner(root, state)
    scanner.scan()
    (root / "C/F/a.pdf").unlink()
    result = scanner.scan()
    doc = state.get_by_path("C/F/a.pdf")
    assert doc is not None and doc.state == "deleted" and result.deleted == 1
    assert result.deleted_doc_ids == [doc.doc_id]


def test_reappearing_file_is_requeued(root: Path, state: StateDB) -> None:
    for name in ("a", "b", "c", "d", "e", "f"):
        write(root, f"C/F/{name}.pdf", name.encode())
    scanner = make_scanner(root, state)
    scanner.scan()
    (root / "C/F/a.pdf").unlink()
    scanner.scan()
    write(root, "C/F/a.pdf", b"a")
    scanner.scan()
    doc = state.get_by_path("C/F/a.pdf")
    assert doc is not None and doc.state == "queued"


def test_missing_root_deletes_nothing(root: Path, state: StateDB, tmp_path: Path) -> None:
    write(root, "C/F/a.pdf")
    scanner = make_scanner(root, state)
    scanner.scan()
    (root / "C/F/a.pdf").unlink()
    (root / "C/F").rmdir()
    (root / "C").rmdir()
    root.rmdir()  # archive not mounted
    result = scanner.scan()
    assert result.outcome == "archive_unavailable" and result.deleted == 0
    assert state.get_by_path("C/F/a.pdf").state == "queued"  # type: ignore[union-attr]
    assert state.get_worker_status().archive_available is False


def test_empty_root_with_indexed_documents_deletes_nothing(root: Path, state: StateDB) -> None:
    write(root, "C/F/a.pdf")
    scanner = make_scanner(root, state)
    scanner.scan()
    (root / "C/F/a.pdf").unlink()
    result = scanner.scan()
    assert result.outcome == "archive_unavailable" and result.deleted == 0


def test_mass_deletion_is_paused(
    root: Path, state: StateDB, caplog: pytest.LogCaptureFixture
) -> None:
    for index in range(10):
        write(root, f"C/F/{index}.pdf", str(index).encode())
    scanner = make_scanner(root, state)
    scanner.scan()
    for index in range(6):
        (root / f"C/F/{index}.pdf").unlink()
    with caplog.at_level(logging.INFO):
        result = scanner.scan()
    assert result.outcome == "mass_deletion_paused" and result.deleted == 0
    assert all(d.state != "deleted" for d in state.all_documents())
    assert state.get_worker_status().message_code == "mass_deletion_paused"
    events = [r for r in caplog.records if r.getMessage() == "rag_scan"]
    assert events and events[-1].__dict__["outcome"] == "mass_deletion_paused"


def test_half_or_less_is_deleted_normally(root: Path, state: StateDB) -> None:
    for index in range(10):
        write(root, f"C/F/{index}.pdf", str(index).encode())
    scanner = make_scanner(root, state)
    scanner.scan()
    for index in range(5):
        (root / f"C/F/{index}.pdf").unlink()
    assert scanner.scan().deleted == 5


def test_symlinks_are_not_followed(root: Path, state: StateDB, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"x")
    try:
        os.symlink(outside, root / "link-dir", target_is_directory=True)
        os.symlink(outside / "secret.pdf", root / "link.pdf")
    except OSError:
        pytest.skip("symlinks not available")
    make_scanner(root, state).scan()
    assert state.all_documents() == []


def test_paths_are_nfc_posix_relative(root: Path, state: StateDB) -> None:
    nfd = unicodedata.normalize("NFD", "Pirrò")
    write(root, f"Cliente/{nfd}/a.pdf")
    make_scanner(root, state).scan()
    (doc,) = state.all_documents()
    assert doc.rel_path == unicodedata.normalize("NFC", f"Cliente/{nfd}/a.pdf")
    assert "\\" not in doc.rel_path


def test_metadata_from_pattern_and_out_of_schema(root: Path, state: StateDB) -> None:
    write(root, "Rossi/F-1/sub/a.pdf", b"1")
    write(root, "Modelli/b.pdf", b"2")
    write(root, "c.pdf", b"3")
    make_scanner(root, state).scan()
    docs = {d.rel_path: d for d in state.all_documents()}
    assert (docs["Rossi/F-1/sub/a.pdf"].cliente, docs["Rossi/F-1/sub/a.pdf"].fascicolo) == (
        "Rossi", "F-1")  # fmt: skip
    assert (docs["Modelli/b.pdf"].cliente, docs["Modelli/b.pdf"].fascicolo) == ("Modelli", None)
    assert (docs["c.pdf"].cliente, docs["c.pdf"].fascicolo) == (None, None)


def test_pattern_compile_and_errors() -> None:
    match = compile_pattern("{cliente}/{fascicolo}/**")
    assert match("A/B/c/d.pdf") == ("A", "B")
    assert match("A/B.pdf") == ("A", None)
    assert match("x.pdf") == (None, None)
    for bad in ("", "/abs/{cliente}", "{cliente}/../x", "{foo}/**", "**/{cliente}", "{cliente"):
        with pytest.raises(PatternError):
            compile_pattern(bad)
    assert normalize_rel("a\\b") == "a/b"


def test_invalid_pattern_is_a_configuration_error(root: Path, state: StateDB) -> None:
    settings = RagSettings(archive_root=root, archive_path_pattern="{nope}/**")
    with pytest.raises(PatternError):
        Scanner(settings, state)


def test_files_are_opened_only_in_binary_read(
    root: Path, state: StateDB, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(root, "C/F/a.pdf")
    modes: list[Any] = []
    real_open = builtins.open

    def spy(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if str(file).startswith(str(root)):
            modes.append(mode)
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    make_scanner(root, state).scan()
    assert modes and set(modes) == {"rb"}


@pytest.mark.skipif(os.name == "nt", reason="chmod semantics differ on Windows")
def test_read_only_root_scans(root: Path, state: StateDB) -> None:
    write(root, "C/F/a.pdf")
    for path in (root / "C/F/a.pdf",):
        path.chmod(0o444)
    for directory in (root / "C/F", root / "C", root):
        directory.chmod(0o555)
    try:
        assert make_scanner(root, state).scan().queued == 1
    finally:
        for directory in (root, root / "C", root / "C/F"):
            directory.chmod(0o755)


def test_log_event_has_counts_only(
    root: Path, state: StateDB, caplog: pytest.LogCaptureFixture
) -> None:
    write(root, "MARKER-PII-cliente/F/MARKER-PII-file.pdf")
    with caplog.at_level(logging.INFO):
        make_scanner(root, state).scan()
    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    if "MARKER-PII" in text:
        pytest.fail("path in the scan log")


def test_unreadable_new_file_is_pending_and_does_not_fail_the_scan(
    root: Path, state: StateDB, caplog: pytest.LogCaptureFixture
) -> None:
    write(root, "C/F/ok.pdf", b"1")
    write(root, "C/F/locked.pdf", b"2")

    def flaky(path: Path) -> str:
        if path.name == "locked.pdf":
            raise PermissionError("secret-marker")
        return hashlib.sha256(path.read_bytes()).hexdigest()

    scanner = make_scanner(root, state, hash_file=flaky)
    with caplog.at_level(logging.INFO):
        result = scanner.scan()
    assert result.outcome == "ok" and result.queued == 1 and result.pending == 1
    assert state.get_by_path("C/F/ok.pdf") is not None
    assert state.get_by_path("C/F/locked.pdf") is None
    assert "secret-marker" not in caplog.text and "locked" not in caplog.text
    scanner._hash = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # file readable again
    again = scanner.scan()
    assert again.queued == 1 and state.get_by_path("C/F/locked.pdf") is not None


def test_unreadable_changed_file_is_retried_at_the_next_scan(root: Path, state: StateDB) -> None:
    path = write(root, "C/F/a.pdf", b"1")
    scanner = make_scanner(root, state)
    scanner.scan()
    write(root, "C/F/a.pdf", b"22")
    scanner._hash = lambda p: (_ for _ in ()).throw(OSError(5, "EIO"))
    result = scanner.scan()
    assert result.outcome == "ok" and result.pending == 1 and result.queued == 0
    scanner._hash = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    assert scanner.scan().queued == 1 and path.exists()


# conferma delle cancellazioni (plan 009, step 3; D15, T-36) --------------------------------------


def _mass_deletion(root: Path, state: StateDB, removed: int = 6) -> Scanner:
    for index in range(10):
        write(root, f"C/F/{index}.pdf", str(index).encode())
    scanner = make_scanner(root, state)
    scanner.scan()
    for index in range(removed):
        (root / f"C/F/{index}.pdf").unlink()
    return scanner


def test_pause_reports_how_many_documents_are_missing(root: Path, state: StateDB) -> None:
    scanner = _mass_deletion(root, state)
    result = scanner.scan()
    assert result.outcome == "mass_deletion_paused" and result.paused_deletions == 6
    assert state.get_worker_status().paused_deletions == 6
    for index in range(6):  # the disk comes back: the number is cleared
        write(root, f"C/F/{index}.pdf", str(index).encode())
    assert scanner.scan().paused_deletions is None
    assert state.get_worker_status().paused_deletions is None


def test_confirmed_deletion_with_the_same_count_is_applied(root: Path, state: StateDB) -> None:
    scanner = _mass_deletion(root, state)
    result = scanner.scan(confirmed_count=6)
    assert result.outcome == "ok" and result.deleted == 6 and len(result.deleted_doc_ids) == 6
    assert result.confirmation_outcome == "applied" and result.paused_deletions is None
    assert sum(d.state == "deleted" for d in state.all_documents()) == 6
    status = state.get_worker_status()
    assert status.message_code is None and status.paused_deletions is None


def test_confirmation_with_another_count_is_stale(root: Path, state: StateDB) -> None:
    scanner = _mass_deletion(root, state, removed=7)
    result = scanner.scan(confirmed_count=6)
    assert result.confirmation_outcome == "stale" and result.deleted == 0
    assert result.outcome == "mass_deletion_paused" and result.paused_deletions == 7
    assert all(d.state != "deleted" for d in state.all_documents())


def test_confirmation_without_a_pause_does_nothing(root: Path, state: StateDB) -> None:
    for index in range(10):
        write(root, f"C/F/{index}.pdf", str(index).encode())
    scanner = make_scanner(root, state)
    scanner.scan()
    (root / "C/F/0.pdf").unlink()  # one file: a normal deletion, no pause
    result = scanner.scan(confirmed_count=1)
    assert result.confirmation_outcome == "not_paused"
    assert result.deleted == 1  # the normal rule applies, the confirmation is not what deleted it


def test_confirmation_never_applies_to_an_unavailable_archive(
    root: Path, state: StateDB, tmp_path: Path
) -> None:
    scanner = _mass_deletion(root, state, removed=10)  # empty archive: archive_unavailable
    result = scanner.scan(confirmed_count=10)
    assert result.outcome == "archive_unavailable" and result.deleted == 0
    assert result.confirmation_outcome == "not_paused"
    assert all(d.state != "deleted" for d in state.all_documents())
    root.rename(tmp_path / "gone")  # missing root: same
    result = scanner.scan(confirmed_count=10)
    assert result.outcome == "archive_unavailable" and result.confirmation_outcome == "not_paused"


def test_no_confirmation_leaves_the_outcome_empty(root: Path, state: StateDB) -> None:
    scanner = _mass_deletion(root, state)
    assert scanner.scan().confirmation_outcome is None

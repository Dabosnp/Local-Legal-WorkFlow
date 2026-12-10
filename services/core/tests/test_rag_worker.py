"""Ingestion worker (plan 008, step 13) with fake conversion, embedding and index."""

import logging
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from llw_core.rag.chunking import Chunk
from llw_core.rag.convert import Block, ParsedDocument
from llw_core.rag.embed import OllamaUnavailableError
from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB, WorkerLock
from llw_core.rag.worker import Worker, apply_resource_limits


class FakeConverter:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.errors: dict[str, Exception] = {}

    def convert(self, path: Path) -> ParsedDocument:
        self.calls.append(path.name)
        if path.name in self.errors:
            raise self.errors[path.name]
        return ParsedDocument(
            file_type=path.suffix.lstrip("."), pages=2, ocr=False, low_text=False,
            blocks=[Block("paragraph", "testo", 1, None, None, "#/texts/0")], document_json="{}",
        )  # fmt: skip


class FakeChunker:
    version = "c1"

    def chunk(self, parsed: ParsedDocument, sha256: str, doc_id: int) -> list[Chunk]:
        return [
            Chunk(
                chunk_id=f"{doc_id}-{i}", doc_id=doc_id, ordinal=i, text="t", body="t",
                page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
                section_title="", token_count=1,
            )
            for i in range(2)
        ]  # fmt: skip


class FakeEmbedder:
    def __init__(self) -> None:
        self.status = "ok"
        self.calls = 0
        self.unavailable = False

    def check_model(self) -> str:
        return self.status

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.unavailable:
            raise OllamaUnavailableError
        return [[0.0] * 1024 for _ in texts]


class FakeIndex:
    def __init__(self) -> None:
        self.docs: dict[int, int] = {}
        self.renamed: list[int] = []
        self.rebuild_required = False
        self.resets = 0
        self.fts = 0

    def replace_document(self, *, doc_id: int, chunks: list[Chunk], **_: Any) -> None:
        self.docs[doc_id] = len(chunks)

    def delete_document(self, doc_id: int) -> None:
        self.docs.pop(doc_id, None)

    def update_document_metadata(self, doc_id: int, **_: Any) -> None:
        self.renamed.append(doc_id)

    def reset(self) -> None:
        self.resets += 1
        self.docs.clear()
        self.rebuild_required = False

    def ensure_fts_index(self) -> None:
        self.fts += 1

    def optimize(self) -> None:
        pass


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "archive"
        self.root.mkdir()
        self.settings = RagSettings(
            archive_root=self.root, index_dir=tmp_path / "idx", stability_window_s=0
        )
        self.state = StateDB(tmp_path / "idx" / "state.db", index_dir=tmp_path / "idx")
        self.converter, self.chunker = FakeConverter(), FakeChunker()
        self.embedder, self.index = FakeEmbedder(), FakeIndex()
        self.worker = Worker(
            self.settings, self.state, self.converter, self.chunker, self.embedder, self.index
        )

    def add(self, rel: str, data: bytes = b"x") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        old = path.stat().st_mtime - 3600
        os.utime(path, (old, old))
        return path


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def test_cycle_scans_converts_embeds_and_indexes(rig: Rig) -> None:
    rig.add("C/F/a.pdf", b"1")
    rig.add("C/F/b.docx", b"2")
    rig.worker.run_once()
    docs = {d.rel_path: d for d in rig.state.all_documents()}
    assert {d.state for d in docs.values()} == {"indexed"}
    assert docs["C/F/a.pdf"].chunks == 2 and docs["C/F/a.pdf"].pages == 2
    assert docs["C/F/a.pdf"].chunker_version == "c1"
    assert set(rig.index.docs) == {d.doc_id for d in docs.values()}
    status = rig.state.get_worker_status()
    assert status.state == "idle" and status.heartbeat_at and status.last_scan_at
    assert status.message_code is None and rig.index.fts >= 1


def test_heartbeat_is_updated_per_document(rig: Rig) -> None:
    rig.add("C/F/a.pdf", b"1")
    rig.add("C/F/b.pdf", b"2")
    beats: list[float | None] = []
    original = rig.state.set_worker_status

    def spy(**fields: Any) -> None:
        if "heartbeat_at" in fields:
            beats.append(fields["heartbeat_at"])
        original(**fields)

    rig.state.set_worker_status = spy  # type: ignore[method-assign]
    rig.worker.run_once()
    assert len(beats) >= 3  # at least once per document plus the cycle start


def test_rename_updates_metadata_without_reconverting(rig: Rig) -> None:
    path = rig.add("C/F/a.pdf", b"same")
    rig.worker.run_once()
    calls, embeds = len(rig.converter.calls), rig.embedder.calls
    (rig.root / "C/G").mkdir()
    os.replace(path, rig.root / "C/G/b.pdf")
    rig.worker.run_once()
    assert len(rig.converter.calls) == calls and rig.embedder.calls == embeds
    assert len(rig.index.renamed) == 1


def test_deleted_files_leave_the_index(rig: Rig) -> None:
    for name in "abcdef":
        rig.add(f"C/F/{name}.pdf", name.encode())
    rig.worker.run_once()
    (rig.root / "C/F/a.pdf").unlink()
    rig.worker.run_once()
    gone = rig.state.get_by_path("C/F/a.pdf")
    assert gone is not None and gone.state == "deleted" and gone.chunks == 0
    assert gone.doc_id not in rig.index.docs and len(rig.index.docs) == 5


def test_restart_requeues_processing_documents_with_attempts(rig: Rig) -> None:
    rig.add("C/F/a.pdf")
    rig.worker.scanner.scan()
    claimed = rig.state.claim_next()
    assert claimed is not None
    rig.worker.run_once()  # recovery at the start of the run
    doc = rig.state.get(claimed.doc_id)
    assert doc is not None and doc.state == "indexed" and doc.attempts == 1


def test_deterministic_failure_is_final_and_does_not_stop_the_queue(rig: Rig) -> None:
    rig.add("C/F/a.pdf", b"1")
    rig.add("C/F/b.pdf", b"2")
    rig.converter.errors["a.pdf"] = DocProcessingError(DocError.ENCRYPTED)
    rig.worker.run_once()
    a, b = rig.state.get_by_path("C/F/a.pdf"), rig.state.get_by_path("C/F/b.pdf")
    assert a and a.state == "failed" and a.error_code == "encrypted"
    assert b and b.state == "indexed"


def test_retryable_failure_is_retried_three_times(rig: Rig) -> None:
    rig.add("C/F/a.pdf")
    rig.converter.errors["a.pdf"] = DocProcessingError(DocError.TIMEOUT)
    for _ in range(3):
        rig.worker.run_once()
    doc = rig.state.get_by_path("C/F/a.pdf")
    assert doc and doc.state == "failed" and doc.error_code == "timeout" and doc.attempts == 3
    assert len(rig.converter.calls) == 3


def test_ollama_down_keeps_the_document_queued_without_consuming_attempts(rig: Rig) -> None:
    rig.add("C/F/a.pdf")
    rig.embedder.unavailable = True
    rig.worker.run_once()
    doc = rig.state.get_by_path("C/F/a.pdf")
    assert doc and doc.state == "queued" and doc.attempts == 0
    assert rig.state.get_worker_status().message_code == "ollama_unavailable"
    rig.embedder.unavailable = False
    rig.worker.run_once()
    assert rig.state.get_by_path("C/F/a.pdf").state == "indexed"  # type: ignore[union-attr]
    assert rig.state.get_worker_status().message_code is None


@pytest.mark.parametrize("status", ["embed_model_missing", "embed_model_mismatch"])
def test_model_problems_stop_processing_but_not_scanning(rig: Rig, status: str) -> None:
    rig.add("C/F/a.pdf")
    rig.embedder.status = status
    rig.worker.run_once()
    assert rig.converter.calls == [] and rig.embedder.calls == 0
    assert rig.state.get_by_path("C/F/a.pdf").state == "queued"  # type: ignore[union-attr]
    assert rig.state.get_worker_status().message_code == status


def test_reindex_all_and_folder(rig: Rig) -> None:
    rig.add("A/F/a.pdf", b"1")
    rig.add("B/F/b.pdf", b"2")
    rig.worker.run_once()
    base = len(rig.converter.calls)
    rig.state.add_reindex_request("folder", "A", "u-1")
    rig.worker.run_once()
    assert rig.converter.calls[base:] == ["a.pdf"]
    rig.state.add_reindex_request("all", None, "u-1")
    rig.worker.run_once()
    assert len(rig.converter.calls) == base + 1 + 2
    rig.worker.run_once()  # taken once only
    assert len(rig.converter.calls) == base + 3


def test_folder_prefix_is_a_path_prefix_not_a_string_prefix(rig: Rig) -> None:
    rig.add("A/F/a.pdf", b"1")
    rig.add("AB/F/b.pdf", b"2")
    rig.worker.run_once()
    base = len(rig.converter.calls)
    rig.state.add_reindex_request("folder", "A", "u-1")
    rig.worker.run_once()
    assert rig.converter.calls[base:] == ["a.pdf"]


def test_index_meta_change_triggers_a_full_rebuild(rig: Rig) -> None:
    rig.add("C/F/a.pdf")
    rig.worker.run_once()
    base = len(rig.converter.calls)
    rig.index.rebuild_required = True
    rig.worker.run_once()
    assert rig.index.resets == 1 and len(rig.converter.calls) == base + 1


def test_second_worker_does_not_start(tmp_path: Path) -> None:
    first, second = WorkerLock(tmp_path), WorkerLock(tmp_path)
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    second.release()
    third = WorkerLock(tmp_path)
    assert third.acquire() is True
    third.release()


def test_resource_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    niced: list[int] = []

    def fake_nice(n: int) -> int:
        niced.append(n)
        return 0

    monkeypatch.setattr(os, "nice", fake_nice, raising=False)
    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    apply_resource_limits(RagSettings(rag_num_threads=3))
    assert os.environ["OMP_THREAD_LIMIT"] == "3" and os.environ["OMP_NUM_THREADS"] == "3"
    assert niced and niced[0] > 0


def test_run_forever_stops_on_event_and_logs(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    rig.add("MARKER-PII-cli/F/MARKER-PII-doc.pdf")
    stop = threading.Event()
    stop.set()
    with caplog.at_level(logging.INFO):
        rig.worker.run_forever(stop)
    events = [r.getMessage() for r in caplog.records]
    assert "rag_worker" in events
    text = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    if "MARKER-PII" in text:
        pytest.fail("path in worker logs")


def test_doc_event_has_ids_counts_and_outcome(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    rig.add("C/F/a.pdf")
    with caplog.at_level(logging.INFO):
        rig.worker.run_once()
    doc_events = [r for r in caplog.records if r.getMessage() == "rag_doc"]
    assert doc_events
    fields = doc_events[0].__dict__
    assert fields["outcome"] == "indexed" and fields["pages"] == 2 and fields["chunks"] == 2
    assert "doc_id" in fields and "duration_ms" in fields


def test_file_vanishing_after_the_scan_does_not_livelock_the_cycle(rig: Rig) -> None:
    rig.add("C/F/a.pdf", b"1")
    rig.add("C/F/b.pdf", b"2")
    original = rig.worker.scanner.scan

    def scan_then_lose_a_file() -> Any:
        result = original()
        (rig.root / "C/F/a.pdf").unlink()
        return result

    rig.worker.scanner.scan = scan_then_lose_a_file  # type: ignore[method-assign,assignment]
    claims = 0
    real_claim = rig.state.claim_next

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal claims
        claims += 1
        assert claims < 10, "the worker keeps claiming the vanished document"
        return real_claim(*args, **kwargs)

    rig.state.claim_next = counted  # type: ignore[method-assign]
    rig.worker.run_once()
    b = rig.state.get_by_path("C/F/b.pdf")
    assert b is not None and b.state == "indexed"
    rig.worker.scanner.scan = original  # type: ignore[method-assign]
    rig.worker.run_once()  # the next scan marks it deleted
    a = rig.state.get_by_path("C/F/a.pdf")
    assert a is not None and a.state == "deleted"


def test_rebuild_pending_does_not_block_deletions_and_renames(rig: Rig) -> None:
    for name in "abcdef":
        rig.add(f"C/F/{name}.pdf", name.encode())
    rig.worker.run_once()
    base = len(rig.converter.calls)

    class Guarded(FakeIndex):
        def _guard(self) -> None:
            if self.rebuild_required:
                raise RuntimeError("index_meta_mismatch")

        def delete_document(self, doc_id: int) -> None:
            self._guard()
            super().delete_document(doc_id)

        def update_document_metadata(self, doc_id: int, **kw: Any) -> None:
            self._guard()
            super().update_document_metadata(doc_id, **kw)

    guarded = Guarded()
    guarded.docs = dict(rig.index.docs)
    rig.worker._index = guarded
    (rig.root / "C/F/a.pdf").unlink()
    os.replace(rig.root / "C/F/b.pdf", rig.root / "C/F/z.pdf")
    guarded.rebuild_required = True
    rig.worker.run_once()  # must not raise, must rebuild
    assert guarded.resets == 1
    a = rig.state.get_by_path("C/F/a.pdf")
    assert a is not None and a.state == "deleted" and a.chunks == 0
    assert a.doc_id not in guarded.docs
    assert len(rig.converter.calls) == base + 5  # a is not re-converted, the others are
    rig.worker.run_once()
    assert guarded.resets == 1


class _Crash(Exception):
    pass


@pytest.mark.parametrize("crash_in", ["requeue", "reset"])
def test_crash_during_a_rebuild_never_leaves_indexed_documents_without_rows(
    rig: Rig, crash_in: str
) -> None:
    for name in "abc":
        rig.add(f"C/F/{name}.pdf", name.encode())
    rig.worker.run_once()
    assert len(rig.index.docs) == 3
    meta_current = {"ok": False, "crash_reset": crash_in == "reset"}  # persisted meta

    class Persisting(FakeIndex):
        def reset(self) -> None:
            if meta_current["crash_reset"]:
                raise _Crash
            super().reset()
            meta_current["ok"] = True

    index = Persisting()
    index.docs = dict(rig.index.docs)
    index.rebuild_required = True
    rig.worker._index = index
    real = rig.state.update_fields
    if crash_in == "requeue":
        calls = 0

        def crashing(*args: Any, **kwargs: Any) -> Any:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise _Crash
            return real(*args, **kwargs)

        rig.state.update_fields = crashing  # type: ignore[method-assign]
    with pytest.raises(_Crash):
        rig.worker.run_once()
    rig.state.update_fields = real  # type: ignore[method-assign]
    meta_current["crash_reset"] = False
    # Restart: a new index object reads the persisted meta.
    restarted = Persisting()
    restarted.rebuild_required = not meta_current["ok"]
    restarted.docs = dict(index.docs)
    rig.worker._index = restarted
    rig.worker.run_once()
    for doc in rig.state.all_documents():
        if doc.state == "indexed":
            assert doc.doc_id in restarted.docs
    assert len(restarted.docs) == 3


# conferma delle cancellazioni (plan 009, step 3; D15, T-36) --------------------------------------


def _paused_rig(rig: Rig, removed: int = 6, total: int = 10) -> None:
    for index in range(total):
        rig.add(f"C/F/{index}.pdf", str(index).encode())
    rig.worker.run_once()
    for index in range(removed):
        (rig.root / f"C/F/{index}.pdf").unlink()
    rig.worker.run_once()


def test_pause_is_visible_and_confirmation_applies_in_the_same_cycle(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    _paused_rig(rig)
    status = rig.state.get_worker_status()
    assert status.message_code == "mass_deletion_paused" and status.paused_deletions == 6
    assert len(rig.index.docs) == 10
    cid = rig.state.add_deletion_confirmation(6, "u-admin")
    with caplog.at_level(logging.INFO):
        rig.worker.run_once()
    assert len(rig.index.docs) == 4  # the chunks left the index in the same cycle
    status = rig.state.get_worker_status()
    assert status.message_code is None and status.paused_deletions is None
    latest = rig.state.latest_deletion_confirmation()
    assert latest is not None and latest.id == cid and latest.outcome == "applied"
    events = [r for r in caplog.records if r.getMessage() == "rag_deletions_confirmed"]
    assert len(events) == 1
    extra = events[0].__dict__
    assert extra["count"] == 6 and extra["outcome"] == "applied" and extra["user_id"] == "u-admin"
    assert "C/F" not in str(extra) and ".pdf" not in str(extra)


def test_stale_confirmation_deletes_nothing(rig: Rig) -> None:
    _paused_rig(rig, removed=7)
    cid = rig.state.add_deletion_confirmation(6, "u-admin")  # the admin read 6, now 7 are missing
    rig.worker.run_once()
    assert len(rig.index.docs) == 10
    latest = rig.state.latest_deletion_confirmation()
    assert latest is not None and latest.id == cid and latest.outcome == "stale"
    assert rig.state.get_worker_status().message_code == "mass_deletion_paused"


def test_confirmation_with_the_archive_unavailable_is_not_paused(rig: Rig) -> None:
    for index in range(10):
        rig.add(f"C/F/{index}.pdf", str(index).encode())
    rig.worker.run_once()
    for index in range(10):
        (rig.root / f"C/F/{index}.pdf").unlink()
    rig.state.add_deletion_confirmation(10, "u-admin")
    rig.worker.run_once()
    assert len(rig.index.docs) == 10
    latest = rig.state.latest_deletion_confirmation()
    assert latest is not None and latest.outcome == "not_paused"
    assert rig.state.get_worker_status().message_code == "archive_unavailable"


def test_confirmation_is_valid_for_one_cycle_only(rig: Rig) -> None:
    _paused_rig(rig, removed=7, total=12)
    rig.state.add_deletion_confirmation(7, "u-admin")
    rig.worker.run_once()
    assert len(rig.index.docs) == 5
    for index in range(7, 10):  # 3 of the 5 remaining are gone: a new mass deletion
        (rig.root / f"C/F/{index}.pdf").unlink()
    rig.worker.run_once()
    assert rig.state.get_worker_status().message_code == "mass_deletion_paused"
    assert len(rig.index.docs) == 5  # nothing deleted without a new confirmation

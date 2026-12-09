"""Ingestion worker (plan 008, step 13; D3, D10, D12, D17): scan, convert, chunk, embed, index.

Runs as ``python -m llw_core.rag.worker``, started and supervised by the core. It is the only
writer of the index and of the ingestion state. Logs carry identifiers, counts, durations and
outcomes only; paths and text never reach them (INV-5).
"""

import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any, Protocol

from llw_core.rag.chunking import Chunk
from llw_core.rag.convert import ParsedDocument
from llw_core.rag.embed import OllamaUnavailableError
from llw_core.rag.errors import DocError, DocProcessingError
from llw_core.rag.paths import resolve_on_disk
from llw_core.rag.scanner import Scanner
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import MAX_ATTEMPTS, DocRecord, StateDB

_log = logging.getLogger("llw_core.rag.worker")
NICE_INCREMENT = 10
HEARTBEAT_EVERY_S = 30
DETERMINISTIC = {
    DocError.ENCRYPTED, DocError.CORRUPTED, DocError.TOO_LARGE, DocError.TOO_MANY_PAGES,
}  # fmt: skip


class Converter(Protocol):
    def convert(self, path: Path) -> ParsedDocument: ...


class Chunker(Protocol):
    version: str

    def chunk(self, parsed: ParsedDocument, file_sha256: str, doc_id: int) -> list[Chunk]: ...


class Embedder(Protocol):
    def check_model(self) -> str: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class IndexLike(Protocol):
    rebuild_required: bool

    def replace_document(
        self, *, doc_id: int, rel_path: str, cliente: str | None, fascicolo: str | None,
        file_type: str, ocr: bool, chunks: list[Chunk], vectors: list[list[float]],
    ) -> None: ...  # fmt: skip

    def delete_document(self, doc_id: int) -> None: ...

    def update_document_metadata(
        self, doc_id: int, *, rel_path: str, cliente: str | None, fascicolo: str | None
    ) -> None: ...

    def reset(self) -> None: ...

    def ensure_fts_index(self) -> None: ...

    def optimize(self) -> None: ...


def apply_resource_limits(settings: RagSettings) -> None:
    """Few threads and low priority: the worker must not starve the chat (R6, D12)."""
    threads = str(settings.rag_num_threads)
    for name in ("OMP_THREAD_LIMIT", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[name] = threads
    nice = getattr(os, "nice", None)
    if nice is not None:
        try:
            nice(NICE_INCREMENT)
        except OSError:
            pass


class Worker:
    def __init__(
        self,
        settings: RagSettings,
        state: StateDB,
        converter: Converter,
        chunker: Chunker,
        embedder: Embedder,
        index: IndexLike,
        scanner: Scanner | None = None,
    ) -> None:
        self._s = settings
        self._state = state
        self._converter = converter
        self._chunker = chunker
        self._embedder = embedder
        self._index = index
        self.scanner = scanner or Scanner(settings, state)
        self._stop = threading.Event()
        self._since_optimize = 0
        # Seconds spent per processed document (kept in memory for the benchmark, never logged).
        self.doc_seconds: dict[int, float] = {}

    # status helpers ------------------------------------------------------------------------

    def _beat(self, **fields: Any) -> None:
        self._state.set_worker_status(heartbeat_at=time.time(), **fields)

    # main loops ----------------------------------------------------------------------------

    def run_forever(self, stop: threading.Event) -> None:
        self._stop = stop
        _log.info("rag_worker", extra={"outcome": "started"})
        self._state.set_worker_status(pid=os.getpid())
        while not stop.is_set():
            try:
                self.run_once()
            except Exception as exc:
                _log.error("rag_worker", extra={"outcome": "cycle_error",
                                                "error_type": type(exc).__name__})  # fmt: skip
            stop.wait(self._s.archive_scan_interval_s)
        self._beat(state="stopped")
        _log.info("rag_worker", extra={"outcome": "stopped"})

    def run_once(self) -> None:
        """One cycle: recovery, scan, index housekeeping, reindex requests, queue."""
        self._state.recover_processing()
        self._state.abandon_taken_confirmations()
        confirmation = self._state.take_deletion_confirmation()
        self._beat(state="scanning", pid=os.getpid())
        try:
            scan = (
                self.scanner.scan()
                if confirmation is None
                else self.scanner.scan(confirmed_count=confirmation.expected_count)
            )
        except Exception:
            if confirmation is not None:
                self._state.finish_deletion_confirmation(confirmation.id, "stale")
            raise
        if confirmation is not None:
            outcome = scan.confirmation_outcome or "not_paused"
            self._state.finish_deletion_confirmation(confirmation.id, outcome)
            _log.info(
                "rag_deletions_confirmed",
                extra={
                    "count": scan.deleted if outcome == "applied" else 0, "outcome": outcome,
                    "user_id": confirmation.requested_by,
                },
            )  # fmt: skip
        changed = bool(scan.deleted_doc_ids or scan.renamed_doc_ids)
        # A pending rebuild comes first: the guarded index refuses renames and deletions until
        # it is reset, and the rebuild re-creates every row from the state anyway.
        if self._index.rebuild_required:
            self._rebuild_all()
        for doc_id in scan.renamed_doc_ids:
            self._apply_rename(doc_id)
        for doc_id in scan.deleted_doc_ids:
            self._apply_delete(doc_id)
        self._purge_deleted()
        self._apply_reindex_requests()
        indexed = self._process_queue(None if scan.outcome == "ok" else scan.outcome)
        if changed or indexed:
            self._refresh_index()
        status = self._state.get_worker_status()
        code = status.message_code
        self._beat(state="idle", message_code=code)

    # index housekeeping --------------------------------------------------------------------

    def _apply_rename(self, doc_id: int) -> None:
        doc = self._state.get(doc_id)
        if doc is not None and doc.state == "indexed":
            self._index.update_document_metadata(
                doc_id, rel_path=doc.rel_path, cliente=doc.cliente, fascicolo=doc.fascicolo
            )

    def _apply_delete(self, doc_id: int) -> None:
        self._index.delete_document(doc_id)
        self._state.update_fields(doc_id, chunks=0)

    def _purge_deleted(self) -> None:
        for doc in self._state.list_by_state("deleted", limit=10_000, offset=0):
            if doc.chunks:
                self._apply_delete(doc.doc_id)

    def _rebuild_all(self) -> None:
        _log.info("rag_worker", extra={"outcome": "index_rebuild"})
        # Requeue first: the persisted index meta is rewritten by ``reset()``, so a crash before
        # it leaves the meta different and the rebuild runs again at restart. The opposite order
        # would leave "indexed" documents without rows after a crash in between.
        for doc in self._state.all_documents():
            if doc.state in ("indexed", "failed", "processing"):
                self._requeue(doc)
        self._index.reset()

    def _requeue(self, doc: DocRecord) -> None:
        self._state.update_fields(doc.doc_id, attempts=0, chunker_version=None)
        if doc.state == "processing":
            self._state.transition(doc.doc_id, "queued")
        elif doc.state != "queued":
            self._state.transition(doc.doc_id, "queued")

    def _apply_reindex_requests(self) -> None:
        for request in self._state.take_reindex_requests():
            prefix = (request.rel_prefix or "").strip("/")
            for doc in self._state.all_documents():
                if doc.state not in ("indexed", "failed"):
                    continue
                if request.scope == "folder" and not (
                    doc.rel_path == prefix or doc.rel_path.startswith(prefix + "/")
                ):
                    continue
                self._requeue(doc)

    def _refresh_index(self) -> None:
        try:
            self._index.ensure_fts_index()
            self._index.optimize()
        except Exception as exc:
            _log.error("rag_worker", extra={"outcome": "optimize_error",
                                            "error_type": type(exc).__name__})  # fmt: skip

    # queue ---------------------------------------------------------------------------------

    def _process_queue(self, scan_code: str | None = None) -> int:
        """``scan_code`` is the scanner's message (archive unavailable, paused mass deletion):
        a healthy model must not hide it, a model problem takes precedence."""
        status = self._embedder.check_model()
        if status != "ok":
            self._state.set_worker_status(message_code=status)
            return 0
        self._state.set_worker_status(message_code=scan_code)
        done = 0
        vanished: set[int] = set()  # not retried in this cycle: the next scan marks them deleted
        while not self._stop.is_set():
            doc = self._state.claim_next(exclude=vanished)
            if doc is None:
                break
            self._beat(state="indexing")
            outcome = self._process(doc)
            if outcome == "indexed":
                done += 1
            if outcome == "file_missing":
                vanished.add(doc.doc_id)
            if outcome == "ollama_unavailable":
                self._state.set_worker_status(message_code="ollama_unavailable")
                break
        return done

    def _process(self, doc: DocRecord) -> str:
        started = time.monotonic()
        fields: dict[str, Any] = {"doc_id": doc.doc_id}
        try:
            path = resolve_on_disk(self._s.archive_root, doc.rel_path)
            parsed = self._converter.convert(path)
            chunks = self._chunker.chunk(parsed, doc.sha256, doc.doc_id)
            vectors = self._embedder.embed([c.text for c in chunks]) if chunks else []
            try:
                self._index.replace_document(
                    doc_id=doc.doc_id, rel_path=doc.rel_path, cliente=doc.cliente,
                    fascicolo=doc.fascicolo, file_type=parsed.file_type, ocr=parsed.ocr,
                    chunks=chunks, vectors=vectors,
                )  # fmt: skip
            except Exception:
                raise DocProcessingError(DocError.INDEX_FAILED) from None
            self._state.update_fields(
                doc.doc_id, pages=parsed.pages, chunks=len(chunks), ocr=int(parsed.ocr),
                low_text=int(parsed.low_text), chunker_version=self._chunker.version,
                embed_digest=self._s.embed_model_digest,
            )  # fmt: skip
            self._state.transition(doc.doc_id, "indexed")
            fields.update(outcome="indexed", pages=parsed.pages, chunks=len(chunks))
            result = "indexed"
        except OllamaUnavailableError:
            self._state.transition(doc.doc_id, "queued")
            fields.update(outcome="ollama_unavailable")
            result = "ollama_unavailable"
        except FileNotFoundError:
            self._state.transition(doc.doc_id, "queued")
            fields.update(outcome="file_missing")
            result = "file_missing"
        except DocProcessingError as exc:
            result = self._fail(doc, exc.code)
            fields.update(outcome=result, error_type=exc.code.value)
        except Exception:
            result = self._fail(doc, DocError.CONVERSION_FAILED)
            fields.update(outcome=result, error_type=DocError.CONVERSION_FAILED.value)
        fields["duration_ms"] = int((time.monotonic() - started) * 1000)
        self.doc_seconds[doc.doc_id] = (
            self.doc_seconds.get(doc.doc_id, 0.0) + fields["duration_ms"] / 1000
        )
        _log.info("rag_doc", extra=fields)
        return result

    def _fail(self, doc: DocRecord, code: DocError) -> str:
        if code is DocError.UNSUPPORTED:
            self._state.transition(doc.doc_id, "skipped", code.value)
            return "skipped"
        if code in DETERMINISTIC:
            self._state.update_fields(doc.doc_id, attempts=doc.attempts + 1)
            self._state.transition(doc.doc_id, "failed", code.value)
            return "failed"
        attempts = doc.attempts + 1
        self._state.update_fields(doc.doc_id, attempts=attempts)
        if attempts >= MAX_ATTEMPTS:
            self._state.transition(doc.doc_id, "failed", code.value)
            return "failed"
        self._state.transition(doc.doc_id, "queued")
        return "retry"


def main() -> int:
    from llw_core.logging_json import configure_logging
    from llw_core.rag.chunking import DocChunker
    from llw_core.rag.convert import ConverterProcess
    from llw_core.rag.embed import EmbedClient
    from llw_core.rag.index import ChunkIndex, IndexSpec
    from llw_core.rag.quiet_logs import silence_third_party
    from llw_core.rag.settings import load_rag_settings
    from llw_core.rag.state import WorkerLock

    configure_logging()
    silence_third_party()
    settings = load_rag_settings()
    apply_resource_limits(settings)
    lock = WorkerLock(settings.index_dir)
    state = StateDB(settings.index_dir / "state.db", index_dir=settings.index_dir)
    if not lock.acquire():
        state.set_worker_status(message_code="already_running")
        _log.error("rag_worker", extra={"outcome": "already_running"})
        return 1
    chunker = DocChunker(
        settings.docling_artifacts_path / "BAAI--bge-m3", max_tokens=settings.chunk_max_tokens
    )
    spec = IndexSpec(settings.embed_model, settings.embed_model_digest, 1024, chunker.version)
    index = ChunkIndex.open(settings.index_dir, state, spec, settings.archive_root)
    converter = ConverterProcess(settings, ocr_enabled=settings.ocr_enabled)
    converter.heartbeat_every_s = HEARTBEAT_EVERY_S
    converter.heartbeat = lambda: state.set_worker_status(heartbeat_at=time.time())
    worker = Worker(settings, state, converter, chunker, EmbedClient(settings), index)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        worker.run_forever(stop)
    finally:
        converter.close()
        lock.release()
    return 0


if __name__ == "__main__":
    sys.exit(main())

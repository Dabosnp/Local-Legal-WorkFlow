"""Incremental scanner of the archive (plan 008, step 5; D10, F-41, F-51; INV-10).

Files are opened only with ``open(path, "rb")``; nothing is ever written under the archive.
Logs carry counts only: archive paths contain client names and count as content (INV-5).
"""

import hashlib
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from llw_core.rag.errors import DocError
from llw_core.rag.paths import compile_pattern, normalize_rel
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import DocRecord, StateDB

_log = logging.getLogger("llw_core.rag.scanner")
SUPPORTED = {".pdf": "pdf", ".docx": "docx"}
IGNORED_NAMES = {"thumbs.db", "desktop.ini"}
MASS_DELETION_RATIO = 0.5
# The 50 % rule needs a minimum of tracked documents: with one or two files any deletion is
# "more than half" and would block the archive forever.
MASS_DELETION_MIN_DOCS = 5
_BLOCK = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(_BLOCK):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class ScanResult:
    outcome: str = "ok"  # ok | archive_unavailable | mass_deletion_paused
    files: int = 0
    queued: int = 0
    skipped: int = 0
    unchanged: int = 0
    renamed: int = 0
    deleted: int = 0
    pending: int = 0
    duration_ms: int = 0
    deleted_doc_ids: list[int] = field(default_factory=list)
    renamed_doc_ids: list[int] = field(default_factory=list)
    # Documents missing while a mass deletion is paused (None outside a pause) and what
    # happened to the admin confirmation given to this scan (None when there was none).
    paused_deletions: int | None = None
    confirmation_outcome: str | None = None  # applied | stale | not_paused


def _ignored(name: str) -> bool:
    lowered = name.lower()
    return name.startswith(".") or name.startswith("~$") or lowered in IGNORED_NAMES


class _WalkIncompleteError(Exception):
    pass


class Scanner:
    def __init__(
        self,
        settings: RagSettings,
        state: StateDB,
        hash_file: Callable[[Path], str] = sha256_file,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._state = state
        self._hash = hash_file
        self._clock = clock
        self._match = compile_pattern(settings.archive_path_pattern)
        # normalised relative path -> path as it is on disk (NTFS does not fold NFC/NFD)
        self._raw: dict[str, str] = {}

    def _walk(self) -> dict[str, tuple[int, int]]:
        root = self._settings.archive_root
        found: dict[str, tuple[int, int]] = {}
        self._raw = {}
        stack = [root]
        try:
            while stack:
                current = stack.pop()
                with os.scandir(current) as entries:
                    for entry in entries:
                        if _ignored(entry.name) or entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            stat = entry.stat(follow_symlinks=False)
                            raw = Path(entry.path).relative_to(root).as_posix()
                            rel = normalize_rel(raw)
                            self._raw[rel] = raw
                            found[rel] = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            raise _WalkIncompleteError from None
        return found

    def scan(self, confirmed_count: int | None = None) -> ScanResult:
        """One scan. ``confirmed_count`` is an admin confirmation of a paused mass deletion
        (plan 009, T-36): it applies only if exactly that many documents are missing now."""
        started = time.monotonic()
        first = ScanResult()
        if confirmed_count is not None:
            first.confirmation_outcome = "not_paused"
        result = self._scan(first, confirmed_count)
        result.duration_ms = int((time.monotonic() - started) * 1000)
        available = result.outcome != "archive_unavailable"
        self._state.set_worker_status(
            last_scan_at=time.time(),
            last_scan_ms=result.duration_ms,
            archive_available=available,
            message_code=None if result.outcome == "ok" else result.outcome,
            paused_deletions=result.paused_deletions,
        )
        _log.info(
            "rag_scan",
            extra={
                "count": result.files, "duration_ms": result.duration_ms,
                "outcome": result.outcome, "queued": result.queued,
                "renamed": result.renamed, "deleted": result.deleted,
                "skipped": result.skipped, "unchanged": result.unchanged,
            },
        )  # fmt: skip
        return result

    def _scan(self, result: ScanResult, confirmed_count: int | None = None) -> ScanResult:
        root = self._settings.archive_root
        if not root.is_dir():
            result.outcome = "archive_unavailable"
            return result
        try:
            files = self._walk()
        except _WalkIncompleteError:
            result.outcome = "archive_unavailable"
            return result
        result.files = len(files)
        docs = self._state.all_documents()
        live = [d for d in docs if d.state != "deleted"]
        if not files and live:
            result.outcome = "archive_unavailable"
            return result
        by_path = {d.rel_path: d for d in docs}
        by_fold = {d.rel_path.casefold(): d for d in docs}
        window_ns = self._settings.stability_window_s * 1_000_000_000
        now_ns = int(self._clock() * 1_000_000_000)
        seen: set[int] = set()
        new_files: list[tuple[str, int, int]] = []
        for rel, (size, mtime_ns) in sorted(files.items()):
            doc = by_path.get(rel)
            if doc is None:
                folded = by_fold.get(rel.casefold())
                if folded is not None and folded.rel_path not in files:
                    cliente, fascicolo = self._match(rel)
                    self._state.update_fields(
                        folded.doc_id, rel_path=rel, cliente=cliente, fascicolo=fascicolo
                    )
                    seen.add(folded.doc_id)
                    result.renamed += 1
                    result.renamed_doc_ids.append(folded.doc_id)
                    continue
            if doc is None:
                if window_ns and now_ns - mtime_ns < window_ns:
                    result.pending += 1
                else:
                    new_files.append((rel, size, mtime_ns))
                continue
            seen.add(doc.doc_id)
            self._existing(doc, rel, size, mtime_ns, now_ns, window_ns, result)
        vanished = [d for d in live if d.doc_id not in seen]
        self._add_new(new_files, vanished, result)
        self._handle_vanished(vanished, len(live), result, confirmed_count)
        return result

    def _try_hash(self, rel: str) -> str | None:
        """SHA-256 of one file; an I/O error (permissions, busy, EIO) never fails the scan."""
        try:
            return self._hash(self._settings.archive_root / self._raw[rel])
        except OSError:
            return None

    def _existing(
        self, doc: DocRecord, rel: str, size: int, mtime_ns: int, now_ns: int, window_ns: int,
        result: ScanResult,
    ) -> None:  # fmt: skip
        if doc.size == size and doc.mtime_ns == mtime_ns and doc.state != "deleted":
            result.unchanged += 1
            return
        if window_ns and now_ns - mtime_ns < window_ns:
            result.pending += 1
            return
        if doc.error_code == DocError.UNSUPPORTED.value and doc.state == "skipped":
            self._state.update_fields(doc.doc_id, size=size, mtime_ns=mtime_ns)
            result.skipped += 1
            return
        digest = self._try_hash(rel)
        if digest is None:  # unreadable right now: retried at the next scan
            result.pending += 1
            return
        if digest == doc.sha256 and doc.state != "deleted":
            self._state.update_fields(doc.doc_id, size=size, mtime_ns=mtime_ns)
            result.unchanged += 1
            return
        self._state.update_fields(
            doc.doc_id, sha256=digest, size=size, mtime_ns=mtime_ns, attempts=0,
            chunker_version=None,
        )  # fmt: skip
        if doc.state != "queued":
            self._state.transition(doc.doc_id, "queued")
        result.queued += 1

    def _add_new(
        self, new_files: list[tuple[str, int, int]], vanished: list[DocRecord],
        result: ScanResult,
    ) -> None:  # fmt: skip
        vanished_by_sha: dict[str, list[DocRecord]] = {}
        for doc in vanished:
            if doc.sha256:
                vanished_by_sha.setdefault(doc.sha256, []).append(doc)
        for rel, size, mtime_ns in new_files:
            cliente, fascicolo = self._match(rel)
            suffix = Path(rel).suffix.lower()
            if suffix not in SUPPORTED:
                self._upsert(rel, cliente, fascicolo, size, mtime_ns, "", suffix.lstrip("."))
                result.skipped += 1
                continue
            digest = self._try_hash(rel)
            if digest is None:  # unreadable right now: retried at the next scan
                result.pending += 1
                continue
            candidates = vanished_by_sha.get(digest)
            if candidates:
                old = candidates.pop(0)
                vanished.remove(old)
                self._state.update_fields(
                    old.doc_id, rel_path=rel, cliente=cliente, fascicolo=fascicolo,
                    size=size, mtime_ns=mtime_ns,
                )  # fmt: skip
                result.renamed += 1
                result.renamed_doc_ids.append(old.doc_id)
                continue
            self._upsert(rel, cliente, fascicolo, size, mtime_ns, digest, SUPPORTED[suffix])
            result.queued += 1

    def _upsert(
        self, rel: str, cliente: str | None, fascicolo: str | None, size: int, mtime_ns: int,
        digest: str, file_type: str,
    ) -> None:  # fmt: skip
        unsupported = digest == ""
        existing = self._state.get_by_path(rel)
        if existing is None:
            self._state.add_document(
                rel_path=rel, cliente=cliente, fascicolo=fascicolo, size=size, mtime_ns=mtime_ns,
                sha256=digest, file_type=file_type,
                state="skipped" if unsupported else "queued",
                error_code=DocError.UNSUPPORTED.value if unsupported else None,
            )  # fmt: skip
            return
        self._state.update_fields(
            existing.doc_id, cliente=cliente, fascicolo=fascicolo, size=size, mtime_ns=mtime_ns,
            sha256=digest, file_type=file_type, attempts=0, chunker_version=None,
        )  # fmt: skip
        target = "skipped" if unsupported else "queued"
        if existing.state != target:
            self._state.transition(
                existing.doc_id, target, DocError.UNSUPPORTED.value if unsupported else None
            )

    def _handle_vanished(
        self, vanished: list[DocRecord], live_count: int, result: ScanResult,
        confirmed_count: int | None = None,
    ) -> None:  # fmt: skip
        if not vanished:
            return
        if (
            live_count >= MASS_DELETION_MIN_DOCS
            and len(vanished) / live_count > MASS_DELETION_RATIO
        ):
            if confirmed_count is None or confirmed_count != len(vanished):
                result.outcome = "mass_deletion_paused"
                result.paused_deletions = len(vanished)
                if confirmed_count is not None:
                    result.confirmation_outcome = "stale"
                return
            result.confirmation_outcome = "applied"
        for doc in vanished:
            self._state.transition(doc.doc_id, "deleted")
            result.deleted_doc_ids.append(doc.doc_id)
            result.deleted += 1

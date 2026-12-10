"""Catalog of folder and file names of the indexed archive (plan 010, step 2; D3, D8, INV-5).

Folder names are client names: nothing here logs, no name is in a ``repr`` or in an error. The
catalog is read from the ingestion state (``state.db``, read-only, own short connection), so it
needs no new column and no rebuild of the index. It is a cache with a short lifetime: a new
folder is recognised after ``PRACTICE_CATALOG_TTL_S`` seconds at most.
"""

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from llw_core.rag.errors import IndexUnavailableError


class PathSource(Protocol):
    def indexed_paths(self) -> list[tuple[int, str]]: ...


@dataclass(frozen=True)
class FolderNode:
    """A folder at any depth; ``documents`` counts the indexed files of its whole subtree."""

    path: str = field(repr=False)
    name: str = field(repr=False)
    depth: int
    documents: int


@dataclass(frozen=True)
class FileEntry:
    doc_id: int
    rel_path: str = field(repr=False)
    name: str = field(repr=False)


@dataclass(frozen=True)
class FolderCatalog:
    nodes: tuple[FolderNode, ...]
    files: tuple[FileEntry, ...]

    @classmethod
    def from_paths(cls, rows: list[tuple[int, str]]) -> "FolderCatalog":
        counts: dict[str, int] = {}
        files: list[FileEntry] = []
        for doc_id, rel in rows:
            parts = rel.split("/")
            files.append(FileEntry(doc_id, rel, parts[-1]))
            for depth in range(1, len(parts)):
                prefix = "/".join(parts[:depth])
                counts[prefix] = counts.get(prefix, 0) + 1
        nodes = tuple(
            FolderNode(path, path.rsplit("/", 1)[-1], path.count("/") + 1, n)
            for path, n in sorted(counts.items())
        )
        return cls(nodes, tuple(files))

    @classmethod
    def load(cls, source: PathSource) -> "FolderCatalog":
        try:
            rows = source.indexed_paths()
        except (sqlite3.Error, OSError):
            raise IndexUnavailableError from None
        return cls.from_paths(rows)

    def node(self, path: str) -> FolderNode | None:
        return next((n for n in self.nodes if n.path == path), None)


class CatalogCache:
    """The catalog, reloaded when older than ``ttl_s`` seconds."""

    def __init__(
        self, source: PathSource, ttl_s: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._source = source
        self._ttl = ttl_s
        self._clock = clock
        self._catalog: FolderCatalog | None = None
        self._loaded_at = 0.0

    def get(self) -> FolderCatalog:
        now = self._clock()
        if self._catalog is None or now - self._loaded_at >= self._ttl:
            self._catalog = FolderCatalog.load(self._source)
            self._loaded_at = now
        return self._catalog

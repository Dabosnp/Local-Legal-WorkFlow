"""LanceDB index of the chunks (plan 008, step 12; D17, D18, INV-8, INV-10).

Only this module talks to LanceDB. Writes go under ``index_dir`` only (checked); the archive is
never touched. ``search_dense`` has a mandatory access filter whose predicate is part of the
query (``prefilter=True``): there is no Python-side filtering of the results.
"""

import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import lancedb
import pyarrow as pa
from lancedb.index import FTS

from llw_core.auth import UserContext
from llw_core.rag.access import AccessFilter
from llw_core.rag.chunking import Chunk
from llw_core.rag.errors import IndexNotReadyError, IndexUnavailableError, SearchFailedError
from llw_core.rag.fsguard import ensure_within
from llw_core.rag.state import IndexMeta, StateDB

TABLE = "chunks"
DIM = 1024
SCHEMA_FIELDS = (
    "chunk_id", "doc_id", "rel_path", "cliente", "fascicolo", "file_type", "page_start",
    "page_end", "section", "paragraph", "paragraph_end", "section_title", "text", "vector",
    "ocr", "chunker_version", "embed_digest", "indexed_at",
)  # fmt: skip
_FILTERABLE = {"cliente", "fascicolo", "file_type"}
# User filters (F-47, D6): client and case match by case-insensitive substring, the file type
# exactly. They narrow the results, they do not protect anything (the access filter does).
_SUBSTRING_FILTERS = {"cliente", "fascicolo"}
_DROP_IN_FILTER_VALUE = re.compile(r"[\x00-\x1f\x7f\\]")
# Everything that is not a letter, a digit or a space is a separator for the full-text parser:
# its query syntax (quotes, colons, parentheses, operators) never reaches LanceDB.
_FTS_NOT_WORD = re.compile(r"[\W_]+", re.UNICODE)
_FTS_MAX_CHARS = 2_000
_RESULT_COLUMNS = [c for c in SCHEMA_FIELDS if c != "vector"]


class IndexMetaMismatchError(Exception):
    """The index was built with another model, dimension or chunker: full rebuild needed."""


@dataclass(frozen=True)
class IndexSpec:
    embed_model: str
    embed_digest: str
    dim: int
    chunker_version: str


def _schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("chunk_id", pa.string()),
            pa.field("doc_id", pa.int64()),
            pa.field("rel_path", pa.string()),
            pa.field("cliente", pa.string()),
            pa.field("fascicolo", pa.string()),
            pa.field("file_type", pa.string()),
            pa.field("page_start", pa.int32()),
            pa.field("page_end", pa.int32()),
            pa.field("section", pa.string()),
            pa.field("paragraph", pa.int32()),
            pa.field("paragraph_end", pa.int32()),
            pa.field("section_title", pa.string()),
            pa.field("text", pa.string()),
            pa.field("vector", pa.list_(pa.float32(), dim)),
            pa.field("ocr", pa.bool_()),
            pa.field("chunker_version", pa.string()),
            pa.field("embed_digest", pa.string()),
            pa.field("indexed_at", pa.float64()),
        ]
    )


def _is_within(path: Path, root: Path) -> bool:
    try:
        ensure_within(path, root)
    except ValueError:
        return False
    return True


def _require_filter(access: object) -> None:
    if not callable(getattr(access, "predicate", None)):
        raise TypeError("an access filter is mandatory")


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _like_literal(value: str) -> str:
    """``value`` as a LIKE pattern body in which ``%`` and ``_`` are literal characters.

    LanceDB supports ``ESCAPE`` only with a backslash (plan 009, step 1), so backslashes and
    control characters are dropped from the value first.
    """
    cleaned = _DROP_IN_FILTER_VALUE.sub("", value).lower()
    if not cleaned.strip():
        raise ValueError("filter value is empty")  # `%%` would filter nothing (review)
    return cleaned.replace("%", "\\%").replace("_", "\\_").replace("'", "''")


MAX_DOC_IDS = 200
MAX_PREFIXES = 200


@dataclass(frozen=True)
class SearchFilters:
    """Typed filters of one search (plan 010, D7, D8, D18); all of them are pre-filters (INV-8).

    ``user`` are the client, case and file type filters of the message; ``rel_prefix`` restricts
    to a sub-tree of the archive, ``doc_ids`` to some documents (match by file name) and
    ``rel_prefixes_any`` to the union of some sub-trees (list of practices enabled for the
    cloud). Values may be client names: nothing here is logged or shown in a ``repr``.
    """

    user: Mapping[str, str] = field(default_factory=dict, repr=False)
    rel_prefix: str | None = field(default=None, repr=False)
    doc_ids: tuple[int, ...] | None = field(default=None, repr=False)
    rel_prefixes_any: tuple[str, ...] | None = field(default=None, repr=False)


def _prefix_literal(prefix: str) -> str:
    """LIKE pattern body: the folder ``prefix`` followed by ``/`` and anything (exact case)."""
    cleaned = _DROP_IN_FILTER_VALUE.sub("", prefix).strip("/")
    if not cleaned.strip():
        raise ValueError("prefix is empty")  # `LIKE '/%'` would filter nothing useful
    escaped = cleaned.replace("%", "\\%").replace("_", "\\_").replace("'", "''")
    return f"{escaped}/%"


def _prefix_predicate(prefix: str) -> str:
    return f"rel_path LIKE '{_prefix_literal(prefix)}' ESCAPE '\\'"


def _doc_ids_predicate(doc_ids: tuple[int, ...]) -> str:
    if not doc_ids or len(doc_ids) > MAX_DOC_IDS:
        raise ValueError("document list must have 1 to 200 items")
    if any(isinstance(i, bool) or not isinstance(i, int) for i in doc_ids):
        raise ValueError("document ids must be integers")
    return "doc_id IN (" + ", ".join(str(int(i)) for i in doc_ids) + ")"


def _full_predicate(
    access: AccessFilter, user: UserContext | None,
    filters: SearchFilters | Mapping[str, str] | None,
) -> str:  # fmt: skip
    """Access predicate AND user filters AND scope: one expression, pre-filtered (INV-8)."""
    _require_filter(access)
    predicate = f"({access.predicate(user)})"
    scope = filters if isinstance(filters, SearchFilters) else SearchFilters(user=filters or {})
    for name, value in scope.user.items():
        if name not in _FILTERABLE:
            raise ValueError("filter not allowed")
        if name in _SUBSTRING_FILTERS:
            predicate += f" AND (lower({name}) LIKE '%{_like_literal(value)}%' ESCAPE '\\')"
        else:
            predicate += f" AND ({name} = {_quote(value)})"
    if scope.rel_prefix is not None:
        predicate += f" AND ({_prefix_predicate(scope.rel_prefix)})"
    if scope.doc_ids is not None:
        predicate += f" AND ({_doc_ids_predicate(scope.doc_ids)})"
    if scope.rel_prefixes_any is not None:
        if not scope.rel_prefixes_any or len(scope.rel_prefixes_any) > MAX_PREFIXES:
            raise ValueError("prefix list must have 1 to 200 items")
        predicate += (
            " AND (" + " OR ".join(_prefix_predicate(p) for p in scope.rel_prefixes_any) + ")"
        )
    return predicate


def _fts_text(query: str) -> str:
    """Plain words only: no operator, quote or field syntax can reach the parser."""
    return _FTS_NOT_WORD.sub(" ", query[:_FTS_MAX_CHARS]).strip()


class _Searchable:
    """The two searches, written once for the writer and the reader (INV-8).

    The access predicate and the user filters are part of the query (``prefilter=True``): there
    is no Python-side filtering of the results.
    """

    def _search_table(self) -> Any:
        raise NotImplementedError

    def search_dense(
        self,
        vector: list[float],
        k: int,
        access: AccessFilter,
        user: UserContext | None = None,
        filters: SearchFilters | Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Nearest chunks. The access predicate is part of the query (pre-filter, INV-8)."""
        predicate = _full_predicate(access, user, filters)
        table = self._search_table()  # may raise IndexUnavailableError / IndexNotReadyError
        try:
            query = (
                table.search(vector).metric("cosine")
                .where(predicate, prefilter=True).select(_RESULT_COLUMNS).limit(k)
            )  # fmt: skip
            rows: list[dict[str, Any]] = query.to_list()
        except Exception:
            raise SearchFailedError from None
        return rows

    def search_text(
        self,
        query: str,
        k: int,
        access: AccessFilter,
        user: UserContext | None = None,
        filters: SearchFilters | Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Full-text search with the same mandatory access pre-filter and user filters."""
        predicate = _full_predicate(access, user, filters)
        words = _fts_text(query)
        if not words:
            return []
        table = self._search_table()  # may raise IndexUnavailableError / IndexNotReadyError
        try:
            rows: list[dict[str, Any]] = (
                table.search(words, query_type="fts")
                .where(predicate, prefilter=True).limit(k).to_list()
            )  # fmt: skip
        except Exception:
            raise SearchFailedError from None
        return rows


class ChunkIndex(_Searchable):
    def __init__(
        self, index_dir: Path, state: StateDB, spec: IndexSpec, archive_root: Path
    ) -> None:
        if _is_within(index_dir, archive_root):
            raise ValueError("the index must not live under the archive")
        self._dir = ensure_within(index_dir / "lancedb", index_dir)
        self._state = state
        self._spec = spec
        self._dir.mkdir(parents=True, exist_ok=True)
        self._db = lancedb.connect(str(self._dir))
        self.rebuild_required = False
        self.table: Any = self._open_table()

    @classmethod
    def open(
        cls, index_dir: Path, state: StateDB, spec: IndexSpec,
        archive_root: Path = Path("/archive"),
    ) -> "ChunkIndex":  # fmt: skip
        index = cls(index_dir, state, spec, archive_root)
        index._check_meta()
        return index

    def _open_table(self) -> Any:
        try:
            return self._db.open_table(TABLE)
        except (ValueError, FileNotFoundError, RuntimeError):
            return self._db.create_table(TABLE, schema=_schema(self._spec.dim))

    def _check_meta(self) -> None:
        stored = self._state.get_index_meta()
        if stored is None:
            self._write_meta()
            return
        same = (
            stored.embed_model == self._spec.embed_model
            and stored.embed_digest == self._spec.embed_digest
            and stored.dim == self._spec.dim
            and stored.chunker_version == self._spec.chunker_version
        )
        self.rebuild_required = not same

    def _write_meta(self) -> None:
        self._state.set_index_meta(
            embed_model=self._spec.embed_model,
            embed_digest=self._spec.embed_digest,
            dim=self._spec.dim,
            chunker_version=self._spec.chunker_version,
        )

    def reset(self) -> None:
        """Drop every chunk and accept the new meta (start of a full reindex)."""
        self._db.drop_table(TABLE)
        self.table = self._db.create_table(TABLE, schema=_schema(self._spec.dim))
        self._write_meta()
        self.rebuild_required = False

    def _guard(self) -> None:
        if self.rebuild_required:
            raise IndexMetaMismatchError

    # writes --------------------------------------------------------------------------------

    def replace_document(
        self, *, doc_id: int, rel_path: str, cliente: str | None, fascicolo: str | None,
        file_type: str, ocr: bool, chunks: list[Chunk], vectors: list[list[float]],
    ) -> None:  # fmt: skip
        """Replace all the chunks of a document in one commit (no mixed old/new state)."""
        self._guard()
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors differ in length")
        now = time.time()
        rows = [
            {
                "chunk_id": c.chunk_id, "doc_id": doc_id, "rel_path": rel_path,
                "cliente": cliente, "fascicolo": fascicolo, "file_type": file_type,
                "page_start": c.page_start, "page_end": c.page_end, "section": c.section,
                "paragraph": c.paragraph, "paragraph_end": c.paragraph_end,
                "section_title": c.section_title, "text": c.text, "vector": v, "ocr": ocr,
                "chunker_version": self._spec.chunker_version,
                "embed_digest": self._spec.embed_digest, "indexed_at": now,
            }
            for c, v in zip(chunks, vectors, strict=True)
        ]  # fmt: skip
        builder = self.table.merge_insert("chunk_id")
        builder = builder.when_matched_update_all().when_not_matched_insert_all()
        builder = builder.when_not_matched_by_source_delete(f"doc_id = {int(doc_id)}")
        builder.execute(pa.Table.from_pylist(rows, schema=_schema(self._spec.dim)))

    def delete_document(self, doc_id: int) -> None:
        self._guard()
        self.table.delete(f"doc_id = {int(doc_id)}")

    def update_document_metadata(
        self, doc_id: int, *, rel_path: str, cliente: str | None, fascicolo: str | None
    ) -> None:
        """Rename or move: only metadata changes, vectors stay as they are."""
        self._guard()
        self.table.update(
            where=f"doc_id = {int(doc_id)}",
            values_sql={
                "rel_path": _quote(rel_path),
                "cliente": "NULL" if cliente is None else _quote(cliente),
                "fascicolo": "NULL" if fascicolo is None else _quote(fascicolo),
            },
        )

    def ensure_fts_index(self) -> None:
        """Italian full-text index (D18); LanceDB scans unindexed rows until ``optimize``."""
        self.table.create_index(
            "text",
            config=FTS(language="Italian", stem=True, remove_stop_words=True, ascii_folding=True),
            replace=True,
        )

    def optimize(self) -> None:
        self.table.optimize()
        try:
            self.table.optimize(cleanup_older_than=None)
        except TypeError:
            pass

    # reads ---------------------------------------------------------------------------------

    def count(self) -> int:
        return int(self.table.count_rows())

    def rows_for_doc(self, doc_id: int, with_vector: bool = False) -> list[dict[str, Any]]:
        columns = [c for c in SCHEMA_FIELDS if with_vector or c != "vector"]
        rows: list[dict[str, Any]] = (
            self.table.search().where(f"doc_id = {int(doc_id)}").select(columns).limit(10**6)
            .to_list()
        )  # fmt: skip
        return rows

    def _search_table(self) -> Any:
        return self.table


class MetaSource(Protocol):
    def get_index_meta(self) -> IndexMeta | None: ...


class ChunkReader(_Searchable):
    """Read-only view of the index for the API process (plan 009, D14; INV-8, INV-10).

    It never creates folders, tables or meta and never writes. Every search reopens the table
    (about 1 ms, plan 009 step 1) so it sees the versions the worker commits, and re-checks the
    persisted meta so an index built with another model, digest or chunker is refused.
    """

    def __init__(self, index_dir: Path, meta_source: MetaSource, spec: IndexSpec) -> None:
        self._path = index_dir / "lancedb"
        self._meta_source = meta_source
        self._spec = spec

    @staticmethod
    def exists(index_dir: Path) -> bool:
        """True when an index folder is there (read-only check: nothing is created)."""
        return (index_dir / "lancedb").is_dir()

    @classmethod
    def open(cls, index_dir: Path, meta_source: MetaSource, spec: IndexSpec) -> "ChunkReader":
        reader = cls(index_dir, meta_source, spec)
        reader._fresh_table()  # raises when the index is absent or not ready
        return reader

    def _fresh_table(self) -> Any:
        if not self._path.is_dir():
            raise IndexUnavailableError
        stored = self._meta_source.get_index_meta()
        if stored is None:
            raise IndexUnavailableError
        same = (
            stored.embed_model == self._spec.embed_model
            and stored.embed_digest == self._spec.embed_digest
            and stored.dim == self._spec.dim
            and stored.chunker_version == self._spec.chunker_version
        )
        if not same:
            raise IndexNotReadyError
        try:
            return lancedb.connect(str(self._path)).open_table(TABLE)
        except Exception:
            raise IndexUnavailableError from None

    def _search_table(self) -> Any:
        return self._fresh_table()

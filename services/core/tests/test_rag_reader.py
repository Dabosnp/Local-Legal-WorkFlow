"""Read-only index reader and full-text search with user filters (plan 009, step 6; D6, D14)."""

import subprocess
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from llw_core.auth import UserContext
from llw_core.rag.access import AllowAllFilter
from llw_core.rag.chunking import Chunk
from llw_core.rag.errors import IndexNotReadyError, IndexUnavailableError, SearchFailedError
from llw_core.rag.index import ChunkIndex, ChunkReader, IndexSpec, SearchFilters
from llw_core.rag.state import IndexMeta, StateDB

DIGEST = "sha256:" + "ab" * 32
SPEC = IndexSpec("bge-m3:567m", DIGEST, 1024, "c1")
MARKER = "MARKER-PII-0d1f"
USER = UserContext(user_id="u-1", role="user")


def vec(hot: int) -> list[float]:
    v = [0.0] * 1024
    v[hot] = 1.0
    return v


def chunk(doc_id: int, n: int, text: str) -> Chunk:
    return Chunk(
        chunk_id=f"c-{doc_id}-{n}", doc_id=doc_id, ordinal=n, text=text, body=text,
        page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
        section_title="", token_count=3,
    )  # fmt: skip


def put(
    index: ChunkIndex, doc_id: int, hot: int, text: str, cliente: str | None = "Rossi Mario",
    fascicolo: str | None = "2026-014",
) -> None:  # fmt: skip
    index.replace_document(
        doc_id=doc_id, rel_path=f"{cliente}/{fascicolo}/{doc_id}.pdf", cliente=cliente,
        fascicolo=fascicolo, file_type="pdf", ocr=False, chunks=[chunk(doc_id, 0, text)],
        vectors=[vec(hot)],
    )  # fmt: skip


class MetaOnly:
    """Meta source that fails the test on any write."""

    def __init__(self, meta: IndexMeta | None) -> None:
        self.meta = meta

    def get_index_meta(self) -> IndexMeta | None:
        return self.meta

    def set_index_meta(self, **_: Any) -> None:
        raise AssertionError("the reader must never write the meta")


@pytest.fixture
def state(tmp_path: Path) -> StateDB:
    return StateDB(tmp_path / "state.db", index_dir=tmp_path)


@pytest.fixture
def writer(tmp_path: Path, state: StateDB) -> ChunkIndex:
    return ChunkIndex.open(tmp_path, state, SPEC)


class Spy:
    def __init__(self, predicate: str = "true") -> None:
        self.predicate_text = predicate
        self.users: list[UserContext | None] = []

    def predicate(self, user: UserContext | None) -> str:
        self.users.append(user)
        return self.predicate_text


# open -----


def test_open_never_creates_folders_tables_or_meta(tmp_path: Path, state: StateDB) -> None:
    empty = tmp_path / "never-indexed"
    with pytest.raises(IndexUnavailableError):
        ChunkReader.open(empty, MetaOnly(None), SPEC)
    assert not empty.exists()  # no mkdir
    assert state.get_index_meta() is None


def test_open_without_a_table_is_unavailable(tmp_path: Path) -> None:
    (tmp_path / "lancedb").mkdir()
    with pytest.raises(IndexUnavailableError):
        ChunkReader.open(tmp_path, MetaOnly(IndexMeta(2, "bge-m3:567m", DIGEST, 1024, "c1")), SPEC)
    assert list((tmp_path / "lancedb").iterdir()) == []  # nothing was created


def test_open_without_a_meta_is_unavailable(tmp_path: Path, writer: ChunkIndex) -> None:
    with pytest.raises(IndexUnavailableError):
        ChunkReader.open(tmp_path, MetaOnly(None), SPEC)


@pytest.mark.parametrize(
    "stored",
    [
        IndexMeta(2, "bge-m3:567m", "sha256:" + "cd" * 32, 1024, "c1"),  # other digest
        IndexMeta(2, "bge-m3:567m", DIGEST, 1024, "c2"),  # other chunker
        IndexMeta(2, "other:1", DIGEST, 1024, "c1"),  # other model
        IndexMeta(2, "bge-m3:567m", DIGEST, 768, "c1"),  # other dimension
    ],
)
def test_open_with_another_meta_is_not_ready(
    tmp_path: Path, writer: ChunkIndex, stored: IndexMeta
) -> None:
    with pytest.raises(IndexNotReadyError):
        ChunkReader.open(tmp_path, MetaOnly(stored), SPEC)


def snapshot(root: Path) -> list[tuple[Path, int]]:
    skip = {"state.db-wal", "state.db-shm"}
    return sorted(
        (p.relative_to(root), p.stat().st_size)
        for p in root.rglob("*")
        if p.is_file() and p.name not in skip
    )


def test_open_leaves_the_files_untouched(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    put(writer, 1, 0, "contratto di locazione")
    before = snapshot(tmp_path)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    reader.search_dense(vec(0), 3, AllowAllFilter(), USER)
    assert snapshot(tmp_path) == before


# versions written by another process -----

WRITER_SCRIPT = textwrap.dedent(
    """
    import sys
    from pathlib import Path
    from llw_core.rag.chunking import Chunk
    from llw_core.rag.index import ChunkIndex, IndexSpec
    from llw_core.rag.state import StateDB

    root = Path(sys.argv[1])
    spec = IndexSpec("bge-m3:567m", "sha256:" + "ab" * 32, 1024, "c1")
    index = ChunkIndex.open(root, StateDB(root / "state.db", index_dir=root), spec)
    def row(doc, text, hot):
        v = [0.0] * 1024
        v[hot] = 1.0
        c = Chunk(chunk_id=f"c-{doc}-0", doc_id=doc, ordinal=0, text=text, body=text, page_start=1,
                  page_end=1, section=None, paragraph=None, paragraph_end=None,
                  section_title="", token_count=3)
        index.replace_document(doc_id=doc, rel_path=f"C/F/{doc}.pdf", cliente="C", fascicolo="F",
                               file_type="pdf", ocr=False, chunks=[c], vectors=[v])
    if sys.argv[2] == "add":
        row(2, "contratto nuovo", 5)
        index.ensure_fts_index()
        index.optimize()
    else:
        index.delete_document(1)
        index.optimize()
    """
)


def run_writer(root: Path, action: str) -> None:
    subprocess.run(  # noqa: S603 - fixed arguments, a test helper
        [sys.executable, "-c", WRITER_SCRIPT, str(root), action],
        check=True, cwd=Path(__file__).resolve().parents[1], capture_output=True,
    )  # fmt: skip


def test_reader_sees_versions_written_by_another_process(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    put(writer, 1, 0, "contratto di locazione")
    writer.ensure_fts_index()
    reader = ChunkReader.open(tmp_path, state, SPEC)
    assert {r["doc_id"] for r in reader.search_dense(vec(0), 10, AllowAllFilter(), USER)} == {1}
    run_writer(tmp_path, "add")
    hits = reader.search_dense(vec(0), 10, AllowAllFilter(), USER)
    assert {r["doc_id"] for r in hits} == {1, 2}
    assert len({r["chunk_id"] for r in hits}) == len(hits)  # nothing duplicated or mixed
    assert {r["doc_id"] for r in reader.search_text("nuovo", 5, AllowAllFilter(), USER)} == {2}
    run_writer(tmp_path, "delete")
    assert {r["doc_id"] for r in reader.search_dense(vec(0), 10, AllowAllFilter(), USER)} == {2}


def test_reader_follows_a_rebuild_without_restarting(tmp_path: Path, state: StateDB) -> None:
    first = ChunkIndex.open(tmp_path, state, SPEC)
    put(first, 1, 0, "contratto")
    reader = ChunkReader.open(tmp_path, state, SPEC)
    assert reader.search_dense(vec(0), 3, AllowAllFilter(), USER)
    other = IndexSpec("bge-m3:567m", DIGEST, 1024, "c2")
    ChunkIndex.open(tmp_path, state, other)  # worker restarts with a new chunker: meta differs
    # persisted meta is still the old one (written by reset()): the spec of the reader is "c2"
    stale_reader = ChunkReader(tmp_path, state, other)
    with pytest.raises(IndexNotReadyError):
        stale_reader.search_dense(vec(0), 3, AllowAllFilter(), USER)
    ChunkIndex.open(tmp_path, state, other).reset()  # rebuild starts: meta is now "c2"
    assert stale_reader.search_dense(vec(0), 3, AllowAllFilter(), USER) == []  # ready, empty


# access filter and user filters, dense and text -----


def seeded(writer: ChunkIndex) -> None:
    put(writer, 1, 0, "contratto di locazione ad uso abitativo", "Rossi Mario", "2026-014")
    put(writer, 2, 0, "contratto di locazione ad uso commerciale", "Bianchi Anna", "2026-020")
    put(writer, 3, 0, "contratto di locazione ad uso foresteria", "O'Brien_%", "2025-001")
    put(writer, 4, 0, "contratto di locazione senza cliente", None, None)
    writer.ensure_fts_index()


def test_both_searches_always_invoke_the_access_filter_with_the_user(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    seeded(writer)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    spy = Spy()
    reader.search_dense(vec(0), 3, spy, USER)
    reader.search_text("contratto", 3, spy, USER)
    assert spy.users == [USER, USER]


def test_access_filter_is_mandatory_for_the_reader(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    reader = ChunkReader.open(tmp_path, state, SPEC)
    with pytest.raises(TypeError):
        reader.search_dense(vec(0), 3)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        reader.search_text("x", 3, None)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["dense", "text"])
@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"cliente": "rossi"}, {1}),
        ({"cliente": "ROSSI MAR"}, {1}),  # case-insensitive substring
        ({"fascicolo": "2026"}, {1, 2}),
        ({"cliente": "bianchi", "fascicolo": "2026-020"}, {2}),
        ({"cliente": "o'brien"}, {3}),
        ({"cliente": "_"}, {3}),  # underscore and percent are literal, not wildcards
        ({"cliente": "%"}, {3}),
        ({"cliente": "rossi", "fascicolo": "2025"}, set()),
        ({"cliente": "' OR 1=1 --"}, set()),
        ({"cliente": "x') OR ('1'='1"}, set()),
        ({"file_type": "pdf"}, {1, 2, 3, 4}),
    ],
)  # fmt: skip
def test_user_filters_are_in_the_prefiltered_predicate(
    tmp_path: Path,
    state: StateDB,
    writer: ChunkIndex,
    kind: str,
    filters: dict[str, str],
    expected: set[int],
) -> None:
    seeded(writer)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    if kind == "dense":
        hits = reader.search_dense(vec(0), 10, AllowAllFilter(), USER, filters)
    else:
        hits = reader.search_text("contratto locazione", 10, AllowAllFilter(), USER, filters)
    assert {h["doc_id"] for h in hits} == expected


def test_user_filter_is_not_a_post_filter(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    """k=1 and the best chunk is NOT the filtered one: a post-filter would return nothing."""
    put(writer, 1, 0, "contratto contratto contratto", "Rossi", "A")
    put(writer, 2, 500, "contratto", "Bianchi", "B")
    writer.ensure_fts_index()
    reader = ChunkReader.open(tmp_path, state, SPEC)
    dense = reader.search_dense(vec(0), 1, AllowAllFilter(), USER, {"cliente": "bianchi"})
    text = reader.search_text("contratto", 1, AllowAllFilter(), USER, {"cliente": "bianchi"})
    assert [h["doc_id"] for h in dense] == [2] and [h["doc_id"] for h in text] == [2]


def test_unknown_filter_names_are_refused(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    reader = ChunkReader.open(tmp_path, state, SPEC)
    with pytest.raises(ValueError):
        reader.search_dense(vec(0), 3, AllowAllFilter(), USER, {"text": "x"})
    with pytest.raises(ValueError):
        reader.search_text("x", 3, AllowAllFilter(), USER, {"doc_id = 1 OR 1": "x"})


# hostile full-text queries -----

HOSTILE = [
    "art. 1453 c.c.", '"', ":", "(", ")", "*", "?", "AND", "-", "n. 907/2026", "", " ",
    "x" * 2000, "fattura AND", '"fattura', "fattura^2", "a:b", "title:foo", "[", "{", "\\",
    "fattura\x00", "NOT", "OR contratto", "contratto~2", "\n\t", "%", "' OR 1=1 --",
]  # fmt: skip


@pytest.mark.parametrize("query", HOSTILE)
def test_hostile_full_text_queries_do_not_raise(
    tmp_path: Path, state: StateDB, writer: ChunkIndex, query: str
) -> None:
    seeded(writer)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    assert isinstance(reader.search_text(query, 5, AllowAllFilter(), USER), list)


def test_full_text_search_still_finds_numbers_and_articles(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    put(writer, 1, 0, "ai sensi dell'art. 1453 c.c. con la sentenza n. 907/2026")
    put(writer, 2, 5, "altro atto senza riferimenti")
    writer.ensure_fts_index()
    reader = ChunkReader.open(tmp_path, state, SPEC)
    assert {
        h["doc_id"] for h in reader.search_text("art. 1453 c.c.", 3, AllowAllFilter(), USER)
    } == {1}
    assert {h["doc_id"] for h in reader.search_text("n. 907/2026", 3, AllowAllFilter(), USER)} == {
        1
    }


def _boom() -> "_Boom":
    return _Boom()


class _Boom:
    """A table whose queries fail with an exception that carries the query text."""

    def search(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(f"cannot parse {MARKER}")


def test_internal_errors_become_search_failed_without_text(
    tmp_path: Path, state: StateDB, writer: ChunkIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = ChunkReader.open(tmp_path, state, SPEC)
    monkeypatch.setattr(reader, "_fresh_table", _boom)
    calls: list[Callable[[], object]] = [
        lambda: reader.search_text(f"{MARKER} query", 3, AllowAllFilter(), USER),
        lambda: reader.search_dense(vec(0), 3, AllowAllFilter(), USER, {"cliente": MARKER}),
    ]
    for call in calls:
        with pytest.raises(SearchFailedError) as info:
            call()
        if MARKER in str(info.value) or MARKER in repr(info.value):
            pytest.fail("query text in the exception")
        assert info.value.__cause__ is None and info.value.__suppress_context__


@pytest.mark.parametrize("kind", ["dense", "text"])
def test_a_filter_value_empty_once_cleaned_is_refused_not_matched_to_everything(
    tmp_path: Path, state: StateDB, writer: ChunkIndex, kind: str
) -> None:
    # review round 1: `[cliente=\\]` became LIKE '%%' and filtered nothing; the index refuses it.
    seeded(writer)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    with pytest.raises(ValueError):
        if kind == "dense":
            reader.search_dense(vec(0), 10, AllowAllFilter(), USER, {"cliente": "\\"})
        else:
            reader.search_text("contratto locazione", 10, AllowAllFilter(), USER, {"cliente": "\\"})


# scope: sub-tree, documents and prefixes in the same pre-filtered predicate (plan 010, step 5) ---


@pytest.mark.parametrize("kind", ["dense", "text"])
@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        (SearchFilters(rel_prefix="Rossi Mario"), {1}),
        (SearchFilters(rel_prefix="Rossi Mario/2026-014"), {1}),
        (SearchFilters(rel_prefix="Rossi"), set()),  # a prefix ends at a folder boundary
        (SearchFilters(rel_prefix="rossi mario"), set()),  # exact, not case-folded
        (SearchFilters(rel_prefix="O'Brien_%"), {3}),
        (SearchFilters(rel_prefix="O'Brien_%/"), {3}),  # a trailing slash is the same folder
        (SearchFilters(rel_prefix="O'Brien__"), set()),  # `_` is literal, not a wildcard
        (SearchFilters(rel_prefix="%"), set()),
        (SearchFilters(rel_prefix="x') OR ('1'='1"), set()),
        (SearchFilters(doc_ids=(2, 3)), {2, 3}),
        (SearchFilters(rel_prefixes_any=("Rossi Mario", "Bianchi Anna")), {1, 2}),
        (SearchFilters(rel_prefix="Rossi Mario", user={"cliente": "bianchi"}), set()),
        (SearchFilters(rel_prefix="Bianchi Anna", user={"cliente": "bianchi"}), {2}),
        (SearchFilters(rel_prefixes_any=("Rossi Mario",), doc_ids=(1, 2)), {1}),
    ],
)  # fmt: skip
def test_scope_filters_are_in_the_prefiltered_predicate(
    tmp_path: Path,
    state: StateDB,
    writer: ChunkIndex,
    kind: str,
    scope: SearchFilters,
    expected: set[int],
) -> None:
    seeded(writer)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    if kind == "dense":
        hits = reader.search_dense(vec(0), 10, AllowAllFilter(), USER, scope)
    else:
        hits = reader.search_text("contratto locazione", 10, AllowAllFilter(), USER, scope)
    assert {h["doc_id"] for h in hits} == expected


def test_scope_filters_are_invoked_together_with_the_access_filter(
    tmp_path: Path, state: StateDB, writer: ChunkIndex
) -> None:
    seeded(writer)
    reader = ChunkReader.open(tmp_path, state, SPEC)
    spy = Spy("doc_id <> 1")
    scope = SearchFilters(rel_prefix="Rossi Mario")
    assert reader.search_dense(vec(0), 5, spy, USER, scope) == []  # access AND prefix
    assert reader.search_text("contratto", 5, spy, USER, scope) == []
    assert spy.users == [USER, USER]


@pytest.mark.parametrize(
    "scope",
    [
        SearchFilters(rel_prefix=""),
        SearchFilters(rel_prefix="/"),
        SearchFilters(rel_prefix="\\\x00"),
        SearchFilters(doc_ids=()),
        SearchFilters(doc_ids=tuple(range(201))),
        SearchFilters(rel_prefixes_any=()),
        SearchFilters(rel_prefixes_any=("a", "")),
    ],
)
def test_empty_or_oversized_scope_values_are_refused(
    tmp_path: Path, state: StateDB, writer: ChunkIndex, scope: SearchFilters
) -> None:
    reader = ChunkReader.open(tmp_path, state, SPEC)
    with pytest.raises(ValueError):
        reader.search_dense(vec(0), 3, AllowAllFilter(), USER, scope)
    with pytest.raises(ValueError):
        reader.search_text("x", 3, AllowAllFilter(), USER, scope)


def test_scope_is_not_a_post_filter(tmp_path: Path, state: StateDB, writer: ChunkIndex) -> None:
    put(writer, 1, 0, "contratto contratto contratto", "Rossi", "A")
    put(writer, 2, 500, "contratto", "Bianchi", "B")
    writer.ensure_fts_index()
    reader = ChunkReader.open(tmp_path, state, SPEC)
    scope = SearchFilters(rel_prefix="Bianchi")
    allow = AllowAllFilter()
    dense = reader.search_dense(vec(0), 1, allow, USER, scope)
    text = reader.search_text("contratto", 1, allow, USER, scope)
    assert [h["doc_id"] for h in dense] == [2] and [h["doc_id"] for h in text] == [2]

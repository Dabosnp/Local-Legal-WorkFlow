"""LanceDB chunk index (plan 008, step 12): schema, atomic replace, meta guard, FTS."""

from pathlib import Path

import pytest

from llw_core.rag.access import AllowAllFilter
from llw_core.rag.chunking import CHUNKER_VERSION, Chunk, chunk_id
from llw_core.rag.index import (
    SCHEMA_FIELDS,
    ChunkIndex,
    IndexMetaMismatchError,
    IndexSpec,
)
from llw_core.rag.state import StateDB

DIGEST = "sha256:" + "ab" * 32
SPEC = IndexSpec(embed_model="bge-m3:567m", embed_digest=DIGEST, dim=1024, chunker_version="c1")


@pytest.fixture
def state(tmp_path: Path) -> StateDB:
    return StateDB(tmp_path / "state.db", index_dir=tmp_path)


@pytest.fixture
def index(tmp_path: Path, state: StateDB) -> ChunkIndex:
    return ChunkIndex.open(tmp_path, state, SPEC)


def vec(hot: int) -> list[float]:
    v = [0.0] * 1024
    v[hot] = 1.0
    return v


def chunk(doc_id: int, n: int, text: str = "testo") -> Chunk:
    return Chunk(
        chunk_id=f"c-{doc_id}-{n}", doc_id=doc_id, ordinal=n, text=text, body=text,
        page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
        section_title="Titolo", token_count=3,
    )  # fmt: skip


def put(index: ChunkIndex, doc_id: int, n: int, hot: int, rel: str = "C/F/a.pdf") -> None:
    index.replace_document(
        doc_id=doc_id, rel_path=rel, cliente="C", fascicolo="F", file_type="pdf", ocr=False,
        chunks=[chunk(doc_id, i, f"contratto di locazione {doc_id} {i}") for i in range(n)],
        vectors=[vec(hot + i) for i in range(n)],
    )  # fmt: skip


def test_schema_has_every_column(index: ChunkIndex) -> None:
    put(index, 1, 1, 0)
    assert set(index.table.schema.names) == set(SCHEMA_FIELDS)
    assert index.table.schema.field("vector").type.list_size == 1024
    assert {
        "chunk_id", "doc_id", "rel_path", "cliente", "fascicolo", "file_type", "page_start",
        "page_end", "section", "paragraph", "section_title", "text", "vector", "ocr",
        "chunker_version", "embed_digest", "indexed_at",
    } <= set(SCHEMA_FIELDS)  # fmt: skip


def test_replace_is_one_operation_and_leaves_no_old_chunks(index: ChunkIndex) -> None:
    put(index, 1, 3, 0)
    put(index, 2, 2, 10)
    before = len(index.table.list_versions())
    put(index, 1, 2, 20)
    assert len(index.table.list_versions()) == before + 1
    rows = index.rows_for_doc(1)
    assert sorted(r["chunk_id"] for r in rows) == ["c-1-0", "c-1-1"]
    assert index.count() == 4  # doc 1 now has 2, doc 2 still has 2


def test_delete_document(index: ChunkIndex) -> None:
    put(index, 1, 2, 0)
    put(index, 2, 2, 10)
    index.delete_document(1)
    assert index.rows_for_doc(1) == [] and len(index.rows_for_doc(2)) == 2


def test_rename_updates_metadata_without_new_vectors(index: ChunkIndex) -> None:
    put(index, 1, 2, 0)
    before = {r["chunk_id"]: r["vector"] for r in index.rows_for_doc(1, with_vector=True)}
    index.update_document_metadata(1, rel_path="C/G/b.pdf", cliente="C", fascicolo="G")
    after = index.rows_for_doc(1, with_vector=True)
    assert {r["rel_path"] for r in after} == {"C/G/b.pdf"}
    assert {r["fascicolo"] for r in after} == {"G"}
    assert {r["chunk_id"]: r["vector"] for r in after}.keys() == before.keys()


def test_meta_is_stored_and_checked(tmp_path: Path, state: StateDB) -> None:
    ChunkIndex.open(tmp_path, state, SPEC)
    meta = state.get_index_meta()
    assert meta is not None and meta.dim == 1024 and meta.embed_digest == DIGEST
    other = IndexSpec("bge-m3:567m", "sha256:" + "cd" * 32, 1024, "c1")
    stale = ChunkIndex.open(tmp_path, state, other)
    assert stale.rebuild_required is True
    with pytest.raises(IndexMetaMismatchError):
        put(stale, 1, 1, 0)
    changed_chunker = ChunkIndex.open(tmp_path, state, IndexSpec("bge-m3:567m", DIGEST, 1024, "c2"))
    assert changed_chunker.rebuild_required is True


def test_reset_clears_the_index_and_accepts_the_new_meta(tmp_path: Path, state: StateDB) -> None:
    first = ChunkIndex.open(tmp_path, state, SPEC)
    put(first, 1, 2, 0)
    new = IndexSpec("bge-m3:567m", DIGEST, 1024, "c2")
    stale = ChunkIndex.open(tmp_path, state, new)
    stale.reset()
    assert stale.rebuild_required is False and stale.count() == 0
    put(stale, 1, 1, 0)
    assert state.get_index_meta().chunker_version == "c2"  # type: ignore[union-attr]


def test_full_text_index_is_italian_and_stems(index: ChunkIndex) -> None:
    put(index, 1, 2, 0)
    index.ensure_fts_index()
    hits = index.search_text("locazioni", k=3, access=AllowAllFilter())
    assert hits and "locazione" in hits[0]["text"]


def test_optimize_keeps_data(index: ChunkIndex) -> None:
    put(index, 1, 2, 0)
    put(index, 2, 2, 5)
    index.ensure_fts_index()
    index.optimize()
    assert index.count() == 4


def test_writes_only_under_the_index_dir(tmp_path: Path, state: StateDB) -> None:
    with pytest.raises(ValueError):
        ChunkIndex.open(Path("/archive/rag"), state, SPEC)


def test_identical_copies_keep_their_own_rows(index: ChunkIndex) -> None:
    """Same file hash in two folders: ids come from the chunker, rows must not overwrite."""
    for doc_id, rel in ((1, "A/F/a.pdf"), (2, "B/F/a.pdf")):
        chunks = [
            Chunk(
                chunk_id=chunk_id(doc_id, "samehash", CHUNKER_VERSION, n), doc_id=doc_id,
                ordinal=n, text="uguale", body="uguale", page_start=1, page_end=1, section=None,
                paragraph=None, paragraph_end=None, section_title="", token_count=1,
            )
            for n in range(2)
        ]  # fmt: skip
        index.replace_document(
            doc_id=doc_id, rel_path=rel, cliente=None, fascicolo=None, file_type="pdf",
            ocr=False, chunks=chunks, vectors=[vec(n) for n in range(2)],
        )  # fmt: skip
    assert len(index.rows_for_doc(1)) == 2 and len(index.rows_for_doc(2)) == 2
    assert index.count() == 4

"""Catalog of folder and file names from the ingestion state (plan 010, step 2; D3, D8, INV-5)."""

import sqlite3
from pathlib import Path

import pytest

from llw_core.rag.catalog import CatalogCache, FolderCatalog
from llw_core.rag.errors import IndexUnavailableError
from llw_core.rag.state import StateDB

MARKER = "MARKER-PII-3f1c2d9e-8a47-4b6e-9c10-5d2a7e8b1f40"


@pytest.fixture
def db(tmp_path: Path) -> StateDB:
    return StateDB(tmp_path / "state.db", index_dir=tmp_path)


def add(db: StateDB, rel: str, state: str = "indexed") -> int:
    record = db.add_document(
        rel_path=rel, cliente=None, fascicolo=None, size=1, mtime_ns=1, sha256="0" * 64,
        file_type="pdf",
    )  # fmt: skip
    if state != "queued":
        db.connection.execute("UPDATE documents SET state=? WHERE doc_id=?", (state, record.doc_id))
    return record.doc_id


def test_indexed_paths_only_indexed_documents(db: StateDB) -> None:
    keep = add(db, "Alfa/Beta/a.pdf")
    add(db, "Alfa/b.pdf", state="failed")
    add(db, "Alfa/c.pdf", state="deleted")
    add(db, "Alfa/d.pdf", state="queued")
    assert db.indexed_paths() == [(keep, "Alfa/Beta/a.pdf")]


def test_indexed_paths_is_read_only(
    db: StateDB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(db, "Alfa/a.pdf")
    seen: list[tuple[object, ...]] = []
    real = sqlite3.connect

    def spy(*args: object, **kwargs: object) -> sqlite3.Connection:
        seen.append((args, kwargs))
        return real(*args, **kwargs)  # type: ignore[call-overload,no-any-return]

    monkeypatch.setattr(sqlite3, "connect", spy)
    before = (tmp_path / "state.db").stat().st_mtime_ns
    db.indexed_paths()
    assert seen and "mode=ro" in str(seen[0][0][0])  # type: ignore[index]
    assert (tmp_path / "state.db").stat().st_mtime_ns == before


def test_folder_nodes_at_every_level_with_subtree_counts() -> None:
    cat = FolderCatalog.from_paths(
        [(1, "A/B/C/x.pdf"), (2, "A/B/y.docx"), (3, "A/z.pdf"), (4, "root.pdf")]
    )
    by_path = {n.path: n for n in cat.nodes}
    assert set(by_path) == {"A", "A/B", "A/B/C"}
    assert by_path["A"].documents == 3
    assert by_path["A/B"].documents == 2
    assert by_path["A/B/C"].documents == 1
    assert by_path["A/B/C"].depth == 3
    assert by_path["A/B/C"].name == "C"
    files = {f.doc_id: f for f in cat.files}
    assert set(files) == {1, 2, 3, 4}
    assert files[1].name == "x.pdf"
    assert files[4].rel_path == "root.pdf"


def test_load_reads_the_state(db: StateDB) -> None:
    add(db, "A/B/x.pdf")
    cat = FolderCatalog.load(db)
    assert {n.path for n in cat.nodes} == {"A", "A/B"}


def test_cache_reloads_after_ttl(db: StateDB) -> None:
    now = [100.0]
    cache = CatalogCache(db, ttl_s=60, clock=lambda: now[0])
    add(db, "A/x.pdf")
    first = cache.get()
    add(db, "B/y.pdf")
    now[0] += 59
    assert cache.get() is first
    now[0] += 2
    second = cache.get()
    assert second is not first
    assert {n.path for n in second.nodes} == {"A", "B"}


def test_unreadable_state_is_index_unavailable(tmp_path: Path) -> None:
    class Broken:
        def indexed_paths(self) -> list[tuple[int, str]]:
            raise sqlite3.OperationalError(MARKER)

    with pytest.raises(IndexUnavailableError) as info:
        FolderCatalog.load(Broken())
    assert MARKER not in repr(info.value) + str(info.value)


def test_missing_state_file_is_index_unavailable(tmp_path: Path) -> None:
    db = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    db.close()
    (tmp_path / "state.db").unlink()
    for suffix in ("-wal", "-shm"):
        (tmp_path / f"state.db{suffix}").unlink(missing_ok=True)
    with pytest.raises(IndexUnavailableError):
        FolderCatalog.load(db)


def test_repr_and_errors_carry_no_names() -> None:
    cat = FolderCatalog.from_paths([(1, f"{MARKER}/{MARKER}.pdf")])
    text = repr(cat) + repr(cat.nodes) + repr(cat.files)
    if MARKER in text:
        pytest.fail("a folder or file name is in a repr")

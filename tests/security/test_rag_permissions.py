"""INV-8: access pre-filter in the index query (ADR 009) and admin-only RAG endpoints.

Index part (plan 008, step 12): the access filter is mandatory, always invoked, and applied inside
the LanceDB query with ``prefilter=True``, never in Python afterwards. Endpoint part: step 14.
"""

import ast
from pathlib import Path

from fastapi.testclient import TestClient

import pytest

from llw_core.rag.access import AccessFilter, AllowAllFilter
from llw_core.rag.chunking import Chunk
from llw_core.rag.index import ChunkIndex, ChunkReader, IndexSpec
from llw_core.rag.state import StateDB

ROOT = Path(__file__).resolve().parents[2]
RAG_DIR = ROOT / "services" / "core" / "llw_core" / "rag"
DIGEST = "sha256:" + "ab" * 32
SPEC = IndexSpec("bge-m3:567m", DIGEST, 1024, "c1")


def vec(hot: int) -> list[float]:
    v = [0.0] * 1024
    v[hot] = 1.0
    return v


def chunk(doc_id: int, n: int, text: str = "t") -> Chunk:
    return Chunk(
        chunk_id=f"c-{doc_id}-{n}", doc_id=doc_id, ordinal=n, text=text, body=text,
        page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
        section_title="", token_count=1,
    )  # fmt: skip


@pytest.fixture
def index(tmp_path: Path) -> ChunkIndex:
    state = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    idx = ChunkIndex.open(tmp_path, state, SPEC)
    # documents 1..4 are close to the query vector (hot=0); document 9 is far from it.
    for doc_id, hot in ((1, 0), (2, 0), (3, 0), (4, 0), (9, 500)):
        idx.replace_document(
            doc_id=doc_id, rel_path=f"C/F/{doc_id}.pdf", cliente="C", fascicolo="F",
            file_type="pdf", ocr=False,
            chunks=[chunk(doc_id, i) for i in range(2)],
            vectors=[vec(hot), vec(hot + 1)],
        )  # fmt: skip
    return idx


class SpyFilter:
    def __init__(self, predicate: str) -> None:
        self._predicate = predicate
        self.calls = 0

    def predicate(self, user: object) -> str:
        self.calls += 1
        return self._predicate


def test_search_requires_an_access_filter(index: ChunkIndex) -> None:
    with pytest.raises(TypeError):
        index.search_dense(vec(0), 3)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        index.search_dense(vec(0), 3, None)  # type: ignore[arg-type]


def test_filter_is_always_invoked_even_when_it_allows_everything(index: ChunkIndex) -> None:
    spy = SpyFilter("true")
    assert len(index.search_dense(vec(0), 5, spy)) == 5
    assert spy.calls == 1
    allow_all: AccessFilter = AllowAllFilter()
    assert allow_all.predicate(None)  # the MVP filter allows everything


def test_predicate_is_a_prefilter_inside_the_query(index: ChunkIndex) -> None:
    only_far = SpyFilter("doc_id = 9")
    results = index.search_dense(vec(0), 5, only_far)
    # With a post-filter the 5 nearest chunks (documents 1-4) would all be removed: empty.
    assert {r["doc_id"] for r in results} == {9}
    assert len(results) == 2


@pytest.mark.parametrize("function_name", ["search_dense", "search_text"])
def test_no_python_filtering_after_the_query(function_name: str) -> None:
    tree = ast.parse((RAG_DIR / "index.py").read_text(encoding="utf-8"))
    function = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function_name
    )
    for node in ast.walk(function):
        if isinstance(node, ast.ListComp | ast.GeneratorExp | ast.SetComp | ast.DictComp):
            assert not any(g.ifs for g in node.generators), "post-query filtering"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in ("filter",), "post-query filtering"
    prefilters = [
        kw
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        for kw in node.keywords
        if kw.arg == "prefilter"
    ]
    assert prefilters and all(
        isinstance(k.value, ast.Constant) and k.value.value is True for k in prefilters
    )


def test_full_text_predicate_is_a_prefilter_inside_the_query(tmp_path: Path) -> None:
    state = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    idx = ChunkIndex.open(tmp_path, state, SPEC)
    # Documents 1-4 match the query much better than document 9.
    for doc_id, text in ((1, "contratto contratto contratto"), (2, "contratto contratto"),
                         (3, "contratto contratto"), (4, "contratto contratto contratto"),
                         (9, "contratto di locazione ad uso abitativo")):  # fmt: skip
        idx.replace_document(
            doc_id=doc_id, rel_path=f"C/F/{doc_id}.pdf", cliente="C", fascicolo="F",
            file_type="pdf", ocr=False, chunks=[chunk(doc_id, 0, text)], vectors=[vec(doc_id)],
        )  # fmt: skip
    idx.ensure_fts_index()
    unrestricted = idx.search_text("contratto", 1, AllowAllFilter())
    assert len(unrestricted) == 1 and unrestricted[0]["doc_id"] != 9
    results = idx.search_text("contratto", 1, SpyFilter("doc_id = 9"))
    # With a post-filter the single best chunk (not document 9) would be removed: empty.
    assert [r["doc_id"] for r in results] == [9]


def test_only_the_index_module_searches_lancedb() -> None:
    for path in sorted(RAG_DIR.glob("*.py")):
        if path.name == "index.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in ("search", "query") and isinstance(
                    node.func.value, ast.Attribute | ast.Name
                ):
                    owner = ast.unparse(node.func.value)
                    assert "table" not in owner and "db" not in owner, path.name
        source = path.read_text(encoding="utf-8")
        assert "lancedb" not in source or path.name in ("quiet_logs.py",), path.name


# --- endpoint part (plan 008, step 14): internal key AND admin role on both routes --------------

ENDPOINTS = [("GET", "/rag/status", None), ("POST", "/rag/reindex", {"scope": "all"})]
# plan 009: the deletion confirmation is admin only too. Without a paused mass deletion an
# admin gets 409 (route reached, nothing to confirm), so it has its own "works" test below.
CONFIRM = ("POST", "/rag/confirm-deletions", {"expected_count": 1})
AUTH_ENDPOINTS = [*ENDPOINTS, CONFIRM]


@pytest.fixture
def rag_client(tmp_path: Path) -> tuple[object, dict[str, str]]:
    import base64
    import secrets

    from fastapi.testclient import TestClient
    from llw_core.main import create_app
    from llw_core.rag.settings import RagSettings
    from llw_core.settings import Settings

    (tmp_path / "litellm_master_key").write_text(secrets.token_hex(24), encoding="utf-8")
    (tmp_path / "core_internal_key").write_text(secrets.token_hex(32), encoding="utf-8")
    (tmp_path / "audit_db_key").write_text(
        base64.b64encode(secrets.token_bytes(32)).decode(), encoding="utf-8"
    )
    settings = Settings(  # type: ignore[call-arg]
        _secrets_dir=tmp_path,
        audit_db_key_file=tmp_path / "audit_db_key",
        core_db_path=tmp_path / "llw.db",
        local_model="test-model:1b",
    )
    rag = RagSettings(archive_root=tmp_path / "a", index_dir=tmp_path / "idx")
    app = create_app(settings, rag_settings=rag, start_rag_worker=False)
    key = settings.core_internal_key.get_secret_value()
    return TestClient(app), {"Authorization": f"Bearer {key}", "X-OpenWebUI-User-Id": "u-1"}


@pytest.mark.parametrize(("method", "path", "body"), AUTH_ENDPOINTS)
def test_rag_endpoints_without_key_are_401(
    rag_client: tuple[TestClient, dict[str, str]], method: str, path: str, body: object
) -> None:
    client, _ = rag_client
    assert client.request(method, path, json=body).status_code == 401


@pytest.mark.parametrize(("method", "path", "body"), AUTH_ENDPOINTS)
def test_rag_endpoints_with_wrong_key_and_admin_role_are_401(
    rag_client: tuple[TestClient, dict[str, str]], method: str, path: str, body: object
) -> None:
    client, headers = rag_client
    wrong = {**headers, "Authorization": "Bearer " + "x" * 40, "X-OpenWebUI-User-Role": "admin"}
    assert client.request(method, path, json=body, headers=wrong).status_code == 401


@pytest.mark.parametrize("role", ["user", "pending", None])
@pytest.mark.parametrize(("method", "path", "body"), AUTH_ENDPOINTS)
def test_rag_endpoints_without_admin_role_are_403(
    rag_client: tuple[TestClient, dict[str, str]],
    method: str,
    path: str,
    body: object,
    role: str | None,
) -> None:
    client, headers = rag_client
    if role:
        headers = {**headers, "X-OpenWebUI-User-Role": role}
    assert client.request(method, path, json=body, headers=headers).status_code == 403


@pytest.mark.parametrize(("method", "path", "body"), ENDPOINTS)
def test_rag_endpoints_with_admin_role_work(
    rag_client: tuple[TestClient, dict[str, str]], method: str, path: str, body: object
) -> None:
    client, headers = rag_client
    admin = {**headers, "X-OpenWebUI-User-Role": "admin"}
    assert client.request(method, path, json=body, headers=admin).status_code in (200, 202)


def test_confirm_deletions_with_admin_role_reaches_the_route(
    rag_client: tuple[TestClient, dict[str, str]],
) -> None:
    client, headers = rag_client
    admin = {**headers, "X-OpenWebUI-User-Role": "admin"}
    r = client.post("/rag/confirm-deletions", json={"expected_count": 1}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "rag_nothing_to_confirm"


# --- reader part (plan 009, step 6; D14, D6): the API reads with a read-only reader -------------


def _reader(tmp_path: Path) -> tuple[ChunkIndex, "ChunkReader"]:
    state = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    idx = ChunkIndex.open(tmp_path, state, SPEC)
    for doc_id, hot, cliente, text in (
        (1, 0, "Rossi", "contratto contratto contratto"),
        (2, 500, "Bianchi", "contratto"),
    ):
        idx.replace_document(
            doc_id=doc_id, rel_path=f"{cliente}/F/{doc_id}.pdf", cliente=cliente, fascicolo="F",
            file_type="pdf", ocr=False, chunks=[chunk(doc_id, 0, text)], vectors=[vec(hot)],
        )  # fmt: skip
    idx.ensure_fts_index()
    return idx, ChunkReader.open(tmp_path, state, SPEC)


def test_reader_requires_and_always_invokes_the_access_filter(tmp_path: Path) -> None:
    from llw_core.auth import UserContext

    _, reader = _reader(tmp_path)
    user = UserContext(user_id="u-7", role="user")
    with pytest.raises(TypeError):
        reader.search_dense(vec(0), 3, None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        reader.search_text("contratto", 3, None)  # type: ignore[arg-type]
    seen: list[object] = []

    class Recording:
        def predicate(self, who: object) -> str:
            seen.append(who)
            return "true"

    reader.search_dense(vec(0), 3, Recording(), user)
    reader.search_text("contratto", 3, Recording(), user)
    assert seen == [user, user]  # once per search, with the user of the request


def test_reader_predicates_are_prefilters_for_access_and_user_filters(tmp_path: Path) -> None:
    _, reader = _reader(tmp_path)
    only_far = SpyFilter("doc_id = 2")
    # k=1: with a post-filter the best chunk (document 1) would be removed and nothing returned.
    assert [r["doc_id"] for r in reader.search_dense(vec(0), 1, only_far)] == [2]
    assert [r["doc_id"] for r in reader.search_text("contratto", 1, only_far)] == [2]
    allow = AllowAllFilter()
    assert [r["doc_id"] for r in reader.search_dense(vec(0), 1, allow, None, {"cliente": "bianchi"})] == [2]
    assert [r["doc_id"] for r in reader.search_text("contratto", 1, allow, None, {"cliente": "bianchi"})] == [2]  # fmt: skip


def test_every_search_function_is_a_prefilter_without_post_filtering() -> None:
    """The AST check covers every definition of the searches (writer and reader share one)."""
    tree = ast.parse((RAG_DIR / "index.py").read_text(encoding="utf-8"))
    functions = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name in ("search_dense", "search_text")
    ]
    assert len(functions) >= 2
    for function in functions:
        for node in ast.walk(function):
            if isinstance(node, ast.ListComp | ast.GeneratorExp | ast.SetComp | ast.DictComp):
                assert not any(g.ifs for g in node.generators), "post-query filtering"
        prefilters = [
            kw
            for node in ast.walk(function)
            if isinstance(node, ast.Call)
            for kw in node.keywords
            if kw.arg == "prefilter"
        ]
        assert prefilters and all(
            isinstance(k.value, ast.Constant) and k.value.value is True for k in prefilters
        )
    reader = next(
        n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "ChunkReader"
    )
    searchable = next(
        n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "_Searchable"
    )
    assert "_Searchable" in [ast.unparse(b) for b in reader.bases]
    assert {f.name for f in functions} <= {
        n.name for n in ast.walk(searchable) if isinstance(n, ast.FunctionDef)
    }  # the searches live in the shared class only: no second, unchecked copy


def test_reader_class_never_writes() -> None:
    tree = ast.parse((RAG_DIR / "index.py").read_text(encoding="utf-8"))
    reader = next(
        n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "ChunkReader"
    )
    forbidden = {
        "mkdir", "create_table", "drop_table", "merge_insert", "add", "delete", "update",
        "create_index", "optimize", "write_text", "write_bytes", "set_index_meta", "reset",
    }  # fmt: skip
    for node in ast.walk(reader):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            assert node.func.attr not in forbidden, node.func.attr


# --- retriever part (plan 009, step 9; INV-8): both searches of every question use the filter ----


class _FixedEmbedder:
    async def embed(self, text: str) -> list[float]:
        return vec(0)


def test_retriever_invokes_the_access_filter_once_per_search_with_the_request_user(
    tmp_path: Path,
) -> None:
    import anyio

    from llw_core.auth import UserContext
    from llw_core.rag.retrieve import Retriever
    from llw_core.rag.settings import RagSettings

    _, reader = _reader(tmp_path)
    user = UserContext(user_id="u-9", role="user")
    seen: list[object] = []

    class Recording:
        def predicate(self, who: object) -> str:
            seen.append(who)
            return "true"

    retriever = Retriever(RagSettings(), reader, _FixedEmbedder(), Recording())
    anyio.run(retriever.retrieve, user, "contratto", {})
    assert seen == [user, user]  # dense and full-text, even if the filter allows everything


def test_a_restrictive_filter_limits_both_dense_and_full_text_results(tmp_path: Path) -> None:
    import anyio

    from llw_core.rag.retrieve import Retriever
    from llw_core.rag.settings import RagSettings

    _, reader = _reader(tmp_path)
    retriever = Retriever(
        RagSettings(relevance_min_similarity=0.0), reader, _FixedEmbedder(), SpyFilter("doc_id = 2")
    )
    result = anyio.run(retriever.retrieve, None, "contratto", {})
    assert {p.doc_id for p in result.passages} == {2}
    assert result.dense_candidates == 1 and result.text_candidates == 1


def test_scope_filters_are_prefilters_and_keep_the_access_filter(tmp_path: Path) -> None:
    """Sub-tree, documents and cloud prefixes live in the pre-filtered predicate (plan 010, INV-8).

    k=1 and the nearest chunk (document 1) is OUTSIDE the scope: a post-filter would return
    nothing, the pre-filter returns the best chunk inside the scope.
    """
    from llw_core.rag.index import SearchFilters

    _, reader = _reader(tmp_path)
    allow = AllowAllFilter()
    for scope in (
        SearchFilters(rel_prefix="Bianchi"),
        SearchFilters(doc_ids=(2,)),
        SearchFilters(rel_prefixes_any=("Bianchi", "Nessuno")),
    ):
        assert [r["doc_id"] for r in reader.search_dense(vec(0), 1, allow, None, scope)] == [2]
        assert [r["doc_id"] for r in reader.search_text("contratto", 1, allow, None, scope)] == [2]
    spy = SpyFilter("doc_id = 1")
    scope = SearchFilters(rel_prefix="Bianchi")
    assert reader.search_dense(vec(0), 1, spy, None, scope) == []  # access AND scope
    assert reader.search_text("contratto", 1, spy, None, scope) == []
    assert spy.calls == 2

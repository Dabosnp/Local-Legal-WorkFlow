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
from llw_core.rag.index import ChunkIndex, IndexSpec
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

"""Hybrid retriever: RRF, relevance threshold, TOP_K and budget (plan 009, step 9; D1-D4, D13)."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from llw_core.auth import UserContext
from llw_core.rag.access import AccessFilter, AllowAllFilter
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.chunking import Chunk
from llw_core.rag.errors import (
    EmbedModelNotReadyError,
    IndexNotReadyError,
    IndexUnavailableError,
    RetrievalUnavailableError,
    SearchFailedError,
)
from llw_core.rag.index import ChunkIndex, ChunkReader, IndexSpec, SearchFilters
from llw_core.rag.relevance import FileNameMatcher
from llw_core.rag.retrieve import (
    NoopReranker,
    RetrievalScope,
    RetrievedPassage,
    Retriever,
)
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB

pytestmark = pytest.mark.anyio
USER = UserContext(user_id="u-1", role="user")
SPEC = IndexSpec("bge-m3:567m", "sha256:" + "ab" * 32, 1024, "c1")


def row(
    chunk_id: str, distance: float | None = None, text: str = "testo", **kw: Any
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "chunk_id": chunk_id, "doc_id": 1, "rel_path": f"C/F/{chunk_id}.pdf", "cliente": "C",
        "fascicolo": "F", "file_type": "pdf", "page_start": 3, "page_end": 4, "section": None,
        "paragraph": None, "paragraph_end": None, "section_title": "", "text": text,
    }  # fmt: skip
    out.update(kw)
    if distance is not None:
        out["_distance"] = distance
    return out


class FakeBackend:
    def __init__(
        self, dense: list[dict[str, Any]], text: list[dict[str, Any]],
        by_ids: dict[tuple[int, ...], list[dict[str, Any]]] | None = None,
    ) -> None:  # fmt: skip
        self.dense, self.text = dense, text
        self.by_ids = by_ids or {}
        self.calls: list[tuple[str, int, AccessFilter, UserContext | None, Any]] = []

    def search_dense(
        self, vector: list[float], k: int, access: AccessFilter, user: UserContext | None = None,
        filters: SearchFilters | Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:  # fmt: skip
        self.calls.append(("dense", k, access, user, filters))
        if isinstance(filters, SearchFilters) and filters.doc_ids is not None:
            return self.by_ids.get(filters.doc_ids, [])
        return self.dense

    def search_text(
        self, query: str, k: int, access: AccessFilter, user: UserContext | None = None,
        filters: SearchFilters | Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:  # fmt: skip
        self.calls.append(("text", k, access, user, filters))
        return self.text


class FakeEmbedder:
    def __init__(self, error: Exception | None = None, hot: int = 0) -> None:
        self.error, self.hot = error, hot
        self.questions: list[str] = []

    async def embed(self, text: str) -> list[float]:
        self.questions.append(text)
        if self.error:
            raise self.error
        vector = [0.0] * 1024
        vector[self.hot] = 1.0
        return vector


def make(
    backend: Any, embedder: FakeEmbedder | None = None, reranker: Any = None, **kw: Any
) -> Retriever:
    return Retriever(
        RagSettings(**kw), backend, embedder or FakeEmbedder(), AllowAllFilter(), reranker
    )


async def test_rrf_fuses_the_two_ranked_lists_by_hand() -> None:
    # dense: A, B, C ; text: C, D.   scores: C = 1/63 + 1/61, A = 1/61, B = D = 1/62
    backend = FakeBackend([row("A", 0.1), row("B", 0.1), row("C", 0.1)], [row("C"), row("D")])
    result = await make(backend, top_k=6).retrieve(USER, "domanda", {})
    assert [p.chunk_id for p in result.passages] == ["C", "A", "B", "D"]  # B before D: by chunk_id


async def test_chunks_in_one_list_only_are_kept_and_ties_are_deterministic() -> None:
    backend = FakeBackend([row("Z", 0.1), row("Y", 0.1)], [row("X"), row("W")])
    ids = [p.chunk_id for p in (await make(backend).retrieve(USER, "q", {})).passages]
    # rank 1 of each list ties (Y/Z loses to...): Z=1/61, X=1/61 -> tie -> "X" < "Z"
    assert ids == ["X", "Z", "W", "Y"]
    again = [p.chunk_id for p in (await make(backend).retrieve(USER, "q", {})).passages]
    assert again == ids


async def test_both_searches_get_the_same_access_filter_user_filters_and_candidates() -> None:
    backend = FakeBackend([row("A", 0.1)], [row("B")])
    filters = {"cliente": "rossi"}
    await make(backend, retrieval_candidates=17).retrieve(USER, "q", filters)
    (kind1, k1, access1, user1, f1), (kind2, k2, access2, user2, f2) = backend.calls
    assert {kind1, kind2} == {"dense", "text"} and k1 == k2 == 17
    assert access1 is access2 and user1 is user2 is USER and f1 == f2 == filters


@pytest.mark.parametrize(
    ("distance", "text_hits", "expected"),
    [
        (0.70, [], "not_found"),  # similarity 0.30 < 0.50, no terms in the question
        (0.70, [row("T")], "not_found"),  # a text hit alone is not a relevance signal any more
        (0.25, [], "ok"),  # similarity 0.75 >= 0.50
        (0.50, [], "ok"),  # exactly on the limit (similarity 0.50)
        (0.51, [], "not_found"),
    ],
)
async def test_dense_threshold_rule(
    distance: float, text_hits: list[dict[str, Any]], expected: str
) -> None:
    backend = FakeBackend([row("A", distance)], text_hits)
    result = await make(backend, relevance_min_similarity=0.5).retrieve(USER, "q", {})
    assert result.outcome == expected
    assert (result.passages == []) is (expected == "not_found")
    assert result.relevance_path == ("dense" if expected == "ok" else "none")


@pytest.mark.parametrize(
    ("text", "min_coverage", "expected"),
    [
        ("il canone di locazione", 0.6, "ok"),  # both terms: coverage 1.0
        ("il canone annuale", 0.6, "not_found"),  # one of two terms: 0.5
        ("il canone annuale", 0.5, "ok"),
        ("altro argomento", 0.1, "not_found"),
    ],
)
async def test_coverage_decides_whether_a_text_hit_is_relevant(
    text: str, min_coverage: float, expected: str
) -> None:
    # The BM25 score of the hit (0.01) plays no role: only the covered terms do.
    backend = FakeBackend([row("A", 0.70)], [row("T", text=text, _score=0.01)])
    result = await make(
        backend, relevance_min_similarity=0.5, relevance_min_coverage=min_coverage
    ).retrieve(USER, "canone locazione", {})
    assert result.outcome == expected
    assert result.relevance_path == ("coverage" if expected == "ok" else "none")


async def test_the_retrieval_does_not_read_the_bm25_score_or_the_size_of_the_index() -> None:
    few = FakeBackend([row("A", 0.70)], [row("T", text="canone locazione", _score=0.2)])
    many = FakeBackend([row("A", 0.70)], [row("T", text="canone locazione", _score=900.0)])
    outcomes = [(await make(b).retrieve(USER, "canone locazione", {})).outcome for b in (few, many)]
    assert outcomes == ["ok", "ok"]


async def test_a_file_name_match_is_a_relevance_signal_and_adds_a_third_list() -> None:
    catalog = FolderCatalog.from_paths([(7, "C/F/Verbale assemblea.pdf"), (8, "C/F/Altro.pdf")])
    matcher = FileNameMatcher(catalog)
    named = row("N", 0.9, text="testo qualunque", doc_id=7)
    backend = FakeBackend([row("A", 0.9)], [], by_ids={(7,): [named]})
    scope = RetrievalScope(file_matcher=matcher)
    result = await make(backend, relevance_min_similarity=0.5).retrieve(
        USER, "verbale assemblea", {}, scope
    )
    assert result.outcome == "ok" and result.relevance_path == "filename"
    assert result.file_candidates == 1 and "N" in [p.chunk_id for p in result.passages]
    third = [c for c in backend.calls if c[0] == "dense" and isinstance(c[4], SearchFilters)]
    assert len(third) == 1 and third[0][4].doc_ids == (7,)  # restricted in the query


async def test_without_a_file_name_match_there_is_no_third_search() -> None:
    catalog = FolderCatalog.from_paths([(8, "C/F/Altro.pdf")])
    backend = FakeBackend([row("A", 0.1)], [])
    scope = RetrievalScope(file_matcher=FileNameMatcher(catalog))
    await make(backend).retrieve(USER, "canone locazione", {}, scope)
    assert [c[0] for c in backend.calls] == ["dense", "text"]


async def test_the_scope_goes_into_both_searches_with_the_user_filters() -> None:
    backend = FakeBackend([row("A", 0.1)], [row("B")])
    scope = RetrievalScope(rel_prefix="C/F", practice_terms=frozenset({"rossi"}))
    await make(backend).retrieve(USER, "canone", {"cliente": "rossi"}, scope)
    for _, _, _, _, passed in backend.calls:
        assert isinstance(passed, SearchFilters)
        assert passed.rel_prefix == "C/F" and dict(passed.user) == {"cliente": "rossi"}


async def test_the_overview_of_an_established_practice_needs_no_threshold() -> None:
    backend = FakeBackend([row("A", 0.95), row("B", 0.96)], [])
    scope = RetrievalScope(rel_prefix="C/F", practice_terms=frozenset({"rossi"}), established=True)
    result = await make(backend, relevance_min_similarity=0.5).retrieve(
        USER, "pratica Rossi", {}, scope
    )
    assert result.outcome == "ok" and result.relevance_path == "practice_overview"
    assert [p.chunk_id for p in result.passages] == ["A", "B"]
    assert [c[0] for c in backend.calls] == ["dense"]  # nothing to search by words


@pytest.mark.parametrize(
    "question",
    [
        "Parlami della pratica Rossi",
        "Fammi un resoconto complessivo dei conmtenuti della pratica",
        "riassumi la pratica Rossi",
    ],
)
async def test_overview_phrasings_of_an_established_practice_are_an_overview(
    question: str,
) -> None:
    backend = FakeBackend([row("A", 0.9)], [])
    scope = RetrievalScope(rel_prefix="C/F", practice_terms=frozenset({"rossi"}), established=True)
    result = await make(backend, relevance_min_similarity=0.9).retrieve(USER, question, {}, scope)
    assert result.outcome == "ok" and result.relevance_path == "practice_overview"


async def test_a_real_content_term_keeps_the_normal_search_and_not_found() -> None:
    backend = FakeBackend([row("A", 0.9)], [])
    scope = RetrievalScope(rel_prefix="C/F", practice_terms=frozenset({"rossi"}), established=True)
    result = await make(backend, relevance_min_similarity=0.9).retrieve(
        USER, "parlami del contenzioso della pratica Rossi", {}, scope
    )
    assert result.outcome == "not_found" and result.relevance_path == "none"


async def test_without_an_established_practice_a_question_without_terms_keeps_the_threshold() -> (
    None
):
    backend = FakeBackend([row("A", 0.95)], [])
    result = await make(backend, relevance_min_similarity=0.5).retrieve(USER, "pratica Rossi", {})
    assert result.outcome == "not_found" and result.reason == ""


async def test_an_established_practice_without_indexed_content_has_its_own_reason() -> None:
    scope = RetrievalScope(rel_prefix="C/F", established=True)
    overview = await make(FakeBackend([], [])).retrieve(USER, "pratica", {}, scope)
    assert (overview.outcome, overview.reason) == ("not_found", "empty_practice")
    asked = await make(FakeBackend([], [])).retrieve(USER, "canone", {}, scope)
    assert (asked.outcome, asked.reason) == ("not_found", "empty_practice")


async def test_an_empty_index_result_is_not_found() -> None:
    result = await make(FakeBackend([], [])).retrieve(USER, "q", {})
    assert result.outcome == "not_found" and result.passages == []


async def test_top_k_and_labels_in_final_order() -> None:
    dense = [row(f"c{i:02d}", 0.1) for i in range(10)]
    result = await make(FakeBackend(dense, []), top_k=4).retrieve(USER, "q", {})
    assert [p.label for p in result.passages] == ["S1", "S2", "S3", "S4"]
    assert [p.chunk_id for p in result.passages] == ["c00", "c01", "c02", "c03"]


async def test_context_budget_in_characters_with_at_least_one_passage() -> None:
    dense = [
        row("A", 0.1, text="x" * 4000),
        row("B", 0.1, text="y" * 4000),
        row("C", 0.1, text="z" * 4000),
    ]
    result = await make(FakeBackend(dense, []), top_k=6, context_max_chars=9000).retrieve(
        USER, "q", {}
    )
    assert [p.chunk_id for p in result.passages] == ["A", "B"]  # C would pass 9000
    huge = [row("H", 0.1, text="h" * 5000)]
    result = await make(FakeBackend(huge, []), context_max_chars=1000).retrieve(USER, "q", {})
    assert [p.chunk_id for p in result.passages] == ["H"]  # never empty because of the budget


async def test_passages_carry_their_provenance_and_the_text() -> None:
    docx = row(
        "D", 0.1, text="testo docx", file_type="docx", page_start=None, page_end=None,
        section="2", paragraph=12, paragraph_end=14, section_title="Premesse", doc_id=7,
    )  # fmt: skip
    result = await make(FakeBackend([row("P", 0.12), docx], [])).retrieve(USER, "q", {})
    pdf, word = result.passages
    assert isinstance(pdf, RetrievedPassage)
    assert (pdf.chunk_id, pdf.doc_id, pdf.rel_path, pdf.file_type) == ("P", 1, "C/F/P.pdf", "pdf")
    assert (pdf.page_start, pdf.page_end) == (3, 4) and pdf.text == "testo"
    assert (word.section, word.paragraph, word.paragraph_end) == ("2", 12, 14)
    assert word.section_title == "Premesse"
    assert pdf.similarity == pytest.approx(0.88) and word.doc_id == 7


async def test_repr_of_a_passage_has_no_text_or_path() -> None:
    result = await make(FakeBackend([row("P", 0.1, text="MARKER-PII-1")], [])).retrieve(
        USER, "q", {}
    )
    if "MARKER-PII-1" in repr(result) or "C/F/P.pdf" in repr(result):
        pytest.fail("content in repr")


async def test_reranker_runs_after_the_fusion_and_noop_keeps_the_order() -> None:
    seen: list[list[str]] = []

    class Spy(NoopReranker):
        def rerank(self, question: str, passages: list[RetrievedPassage]) -> list[RetrievedPassage]:
            seen.append([p.chunk_id for p in passages])
            return super().rerank(question, passages)

    backend = FakeBackend([row("A", 0.1), row("B", 0.1)], [row("B")])
    result = await make(backend, reranker=Spy()).retrieve(USER, "q", {})
    assert seen == [["B", "A"]] and [p.chunk_id for p in result.passages] == ["B", "A"]


@pytest.mark.parametrize(
    "error",
    [
        IndexUnavailableError(), IndexNotReadyError(), EmbedModelNotReadyError(),
        RetrievalUnavailableError(), SearchFailedError(),
    ],
)  # fmt: skip
async def test_failures_are_typed_and_there_is_no_text_only_fallback(error: Exception) -> None:
    backend = FakeBackend([row("A", 0.1)], [row("B")])
    with pytest.raises(type(error)) as info:
        await make(backend, FakeEmbedder(error)).retrieve(USER, "q", {})
    assert str(info.value) == ""
    assert backend.calls == []  # the full-text search is NOT used when the embedding fails

    class Broken(FakeBackend):
        def search_dense(self, *a: Any, **k: Any) -> list[dict[str, Any]]:
            raise error

    broken = Broken([], [row("B")])
    with pytest.raises(type(error)):
        await make(broken).retrieve(USER, "q", {})
    assert broken.calls == []


async def test_text_search_failure_is_not_hidden() -> None:
    class Broken(FakeBackend):
        def search_text(self, *a: Any, **k: Any) -> list[dict[str, Any]]:
            raise SearchFailedError

    with pytest.raises(SearchFailedError):
        await make(Broken([row("A", 0.1)], [])).retrieve(USER, "q", {})


async def test_with_a_real_index(tmp_path: Path) -> None:
    state = StateDB(tmp_path / "state.db", index_dir=tmp_path)
    index = ChunkIndex.open(tmp_path, state, SPEC)
    for doc_id, hot, text in (
        (1, 0, "contratto di locazione ad uso abitativo canone mensile"),
        (2, 500, "sentenza n. 907/2026 sull'art. 1453 c.c."),
    ):
        c = Chunk(chunk_id=f"c{doc_id}", doc_id=doc_id, ordinal=0, text=text, body=text,
                  page_start=1, page_end=1, section=None, paragraph=None, paragraph_end=None,
                  section_title="", token_count=5)  # fmt: skip
        vector = [0.0] * 1024
        vector[hot] = 1.0
        index.replace_document(
            doc_id=doc_id, rel_path=f"C/F/{doc_id}.pdf", cliente="C", fascicolo="F",
            file_type="pdf", ocr=False, chunks=[c], vectors=[vector],
        )  # fmt: skip
    index.ensure_fts_index()
    reader = ChunkReader.open(tmp_path, state, SPEC)
    result = await make(reader).retrieve(USER, "art. 1453 c.c.", {})
    assert result.outcome == "ok" and result.passages[0].doc_id == 2  # found by the text search

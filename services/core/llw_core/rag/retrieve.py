"""Hybrid retrieval (plan 009, step 9; D1-D4, D13, INV-8, INV-9, INV-11).

A question becomes two searches on the index, both with the access pre-filter and the user filters
inside the query (``rag/index.py``): dense (bge-m3) and full-text (Italian). They are fused with
Reciprocal Rank Fusion written here, so the order is deterministic and testable by hand. Below the
relevance threshold the answer is "not found" and the model is never called (F-46). A failure of
either search, of the embedding or of the index is an error, never a text-only fallback (D13).

Nothing here logs: counts and durations are reported by the caller (INV-5, D24).
"""

import asyncio
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from llw_core.auth import UserContext
from llw_core.rag.access import AccessFilter
from llw_core.rag.index import SearchFilters
from llw_core.rag.settings import RagSettings


class SearchBackend(Protocol):
    def search_dense(
        self, vector: list[float], k: int, access: AccessFilter, user: UserContext | None = None,
        filters: SearchFilters | Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]: ...  # fmt: skip

    def search_text(
        self, query: str, k: int, access: AccessFilter, user: UserContext | None = None,
        filters: SearchFilters | Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]: ...  # fmt: skip


class QuestionEmbedder(Protocol):
    async def embed(self, text: str) -> list[float]: ...


@dataclass(frozen=True)
class RetrievedPassage:
    """A passage handed to the model as ``[label]``; the path and the text stay out of repr."""

    label: str
    chunk_id: str
    doc_id: int
    rel_path: str = field(repr=False)
    file_type: str
    page_start: int | None
    page_end: int | None
    section: str | None
    paragraph: int | None
    paragraph_end: int | None
    section_title: str = field(repr=False)
    text: str = field(repr=False)
    similarity: float | None = None  # dense cosine similarity, when the dense search found it


@dataclass(frozen=True)
class RetrievalResult:
    outcome: str  # "ok" | "not_found"
    passages: list[RetrievedPassage]
    dense_candidates: int = 0
    text_candidates: int = 0
    retrieval_ms: int = 0


class Reranker(Protocol):
    def rerank(self, question: str, passages: list[RetrievedPassage]) -> list[RetrievedPassage]: ...


class NoopReranker:
    """No reranker model in this phase (ADR 013, D2): the fused order is kept."""

    def rerank(self, question: str, passages: list[RetrievedPassage]) -> list[RetrievedPassage]:
        return passages


def _passage(row: Mapping[str, Any], similarity: float | None) -> RetrievedPassage:
    return RetrievedPassage(
        label="",
        chunk_id=str(row["chunk_id"]),
        doc_id=int(row["doc_id"]),
        rel_path=str(row["rel_path"]),
        file_type=str(row["file_type"]),
        page_start=row.get("page_start"),
        page_end=row.get("page_end"),
        section=row.get("section"),
        paragraph=row.get("paragraph"),
        paragraph_end=row.get("paragraph_end"),
        section_title=str(row.get("section_title") or ""),
        text=str(row["text"]),
        similarity=similarity,
    )


class Retriever:
    def __init__(
        self,
        settings: RagSettings,
        backend: SearchBackend,
        embedder: QuestionEmbedder,
        access: AccessFilter,
        reranker: Reranker | None = None,
    ) -> None:
        self._s = settings
        self._backend = backend
        self._embedder = embedder
        self._access = access
        self._reranker: Reranker = reranker or NoopReranker()

    async def retrieve(
        self, user: UserContext | None, question: str, filters: Mapping[str, str]
    ) -> RetrievalResult:
        started = time.monotonic()
        vector = await self._embedder.embed(question)  # fails first: no text-only fallback (D13)
        k = self._s.retrieval_candidates
        dense = await asyncio.to_thread(
            self._backend.search_dense, vector, k, self._access, user, filters
        )
        text = await asyncio.to_thread(
            self._backend.search_text, question, k, self._access, user, filters
        )
        elapsed = int((time.monotonic() - started) * 1000)
        best = max((1.0 - float(r["_distance"]) for r in dense), default=None)
        relevant_dense = best is not None and best >= self._s.relevance_min_similarity
        floor = self._s.text_min_score
        relevant_text = any(float(r.get("_score", 0.0)) >= floor for r in text)
        if not relevant_dense and not relevant_text:
            return RetrievalResult("not_found", [], len(dense), len(text), elapsed)
        fused = self._fuse(dense, text)
        ranked = self._reranker.rerank(question, fused)
        return RetrievalResult("ok", self._select(ranked), len(dense), len(text), elapsed)

    def _fuse(
        self, dense: list[dict[str, Any]], text: list[dict[str, Any]]
    ) -> list[RetrievedPassage]:
        rrf_k = self._s.rrf_k
        scores: dict[str, float] = {}
        rows: dict[str, dict[str, Any]] = {}
        similarity: dict[str, float] = {}
        for rank, row in enumerate(dense, start=1):
            cid = str(row["chunk_id"])
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
            rows[cid] = row
            similarity[cid] = 1.0 - float(row["_distance"])
        for rank, row in enumerate(text, start=1):
            cid = str(row["chunk_id"])
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
            rows.setdefault(cid, row)
        order = sorted(scores, key=lambda cid: (-scores[cid], cid))
        return [_passage(rows[cid], similarity.get(cid)) for cid in order]

    def _select(self, ranked: list[RetrievedPassage]) -> list[RetrievedPassage]:
        chosen: list[RetrievedPassage] = []
        used = 0
        for passage in ranked:
            if len(chosen) >= self._s.top_k:
                break
            if chosen and used + len(passage.text) > self._s.context_max_chars:
                break
            used += len(passage.text)
            chosen.append(passage)
        return [replace(p, label=f"S{i}") for i, p in enumerate(chosen, start=1)]

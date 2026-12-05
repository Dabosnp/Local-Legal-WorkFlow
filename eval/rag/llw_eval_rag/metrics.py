"""Pure metrics of the ingestion evaluation (plan 008, step 3, D15).

A *chunk* is a dict with ``rel_path``, ``text``, ``page_start``/``page_end`` (PDF) or
``section``/``paragraph``/``paragraph_end`` (DOCX). An *expected* entry is the gold ``expected``
object. ``chunks_by_path`` maps a relative path to the chunks of that document.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

Chunk = Mapping[str, Any]
_HYPHEN_BREAK = re.compile(r"-\s*\n\s*")
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Join words broken at the end of a line and collapse whitespace."""
    text = unicodedata.normalize("NFC", text)
    return _SPACES.sub(" ", _HYPHEN_BREAK.sub("", text)).strip()


def _position_ok(chunk: Chunk, exp: Mapping[str, Any]) -> bool:
    page = exp.get("page")
    if page is not None:
        start, end = chunk.get("page_start"), chunk.get("page_end")
        return start is not None and end is not None and start <= page <= end
    if chunk.get("section") != exp.get("section"):
        return False
    first = chunk.get("paragraph")
    last = chunk.get("paragraph_end") or first
    paragraph = exp.get("paragraph")
    return (
        first is not None
        and last is not None
        and paragraph is not None
        and (first <= paragraph <= last)
    )


def _contains(chunk: Chunk, exp: Mapping[str, Any]) -> bool:
    return normalize(str(exp["snippet"])) in normalize(str(chunk["text"]))


def _fraction(hits: int, total: int) -> float:
    return hits / total if total else 0.0


def page_accuracy(
    expected: Sequence[Mapping[str, Any]], chunks_by_path: Mapping[str, Sequence[Chunk]]
) -> float:
    """Share of snippets found in a chunk whose provenance includes the expected position."""
    hits = 0
    for exp in expected:
        chunks = chunks_by_path.get(str(exp["path"]), ())
        hits += any(_contains(c, exp) and _position_ok(c, exp) for c in chunks)
    return _fraction(hits, len(expected))


def chunk_coverage(
    expected: Sequence[Mapping[str, Any]], chunks_by_path: Mapping[str, Sequence[Chunk]]
) -> float:
    """Share of snippets lying entirely inside a single chunk."""
    hits = 0
    for exp in expected:
        chunks = chunks_by_path.get(str(exp["path"]), ())
        hits += any(_contains(c, exp) for c in chunks)
    return _fraction(hits, len(expected))


def _best_similarity(snippet: str, text: str) -> float:
    snippet, text = normalize(snippet), normalize(text)
    if not snippet or not text:
        return 0.0
    if snippet in text:
        return 1.0
    width = len(snippet)
    step = max(1, width // 8)
    best = 0.0
    for start in range(0, max(1, len(text) - width + 1), step):
        window = text[start : start + width + step]
        ratio = difflib.SequenceMatcher(None, snippet, window, autojunk=False).ratio()
        best = max(best, ratio)
    return best


def ocr_snippet_recall(
    expected: Sequence[Mapping[str, Any]],
    chunks_by_path: Mapping[str, Sequence[Chunk]],
    threshold: float,
) -> float:
    """Share of snippets recovered with similarity >= threshold (scanned documents only)."""
    hits = 0
    for exp in expected:
        chunks = chunks_by_path.get(str(exp["path"]), ())
        best = max(
            (_best_similarity(str(exp["snippet"]), str(c["text"])) for c in chunks),
            default=0,
        )
        hits += best >= threshold
    return _fraction(hits, len(expected))


def _rank_of(ranked: Sequence[Chunk], exp: Mapping[str, Any]) -> int | None:
    for rank, chunk in enumerate(ranked, start=1):
        if chunk.get("rel_path", exp["path"]) == exp["path"] and _contains(chunk, exp):
            return rank
    return None


def recall_at_k(
    ranked_lists: Sequence[Sequence[Chunk]],
    expected: Sequence[Mapping[str, Any]],
    k: int,
) -> float:
    ranks = [_rank_of(r, e) for r, e in zip(ranked_lists, expected, strict=True)]
    return _fraction(sum(r is not None and r <= k for r in ranks), len(ranks))


def mrr(
    ranked_lists: Sequence[Sequence[Chunk]], expected: Sequence[Mapping[str, Any]]
) -> float:
    ranks = [_rank_of(r, e) for r, e in zip(ranked_lists, expected, strict=True)]
    return sum(1 / r for r in ranks if r) / len(ranks) if ranks else 0.0


def low_text_flagged(flagged: set[str], expected: set[str]) -> float:
    """Share of the documents built to be low-text that the pipeline flagged."""
    if not expected:
        return 1.0
    return len(flagged & expected) / len(expected)

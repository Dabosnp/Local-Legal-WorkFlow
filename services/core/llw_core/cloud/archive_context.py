"""Real archive context for `archivio-cloud-anonimizzato` (plan 009, step 12; D10-D13, INV-11).

The retriever is the one of the local archive (INV-8: the access pre-filter is inside the query).
Passages become ``Passage(source_id="S1", text=...)``; where each one comes from is kept apart in
``Passage.source`` and saved encrypted with the draft. Logs: nothing here logs.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from llw_core.auth import UserContext
from llw_core.cloud.context import Passage
from llw_core.rag.citations import SourceRef, format_source
from llw_core.rag.query_filters import parse_question
from llw_core.rag.retrieve import RetrievalResult
from llw_core.rag.service import RetrievalProvider


@dataclass(frozen=True)
class ArchiveContext:
    """What the draft needs from the archive for one question."""

    question: str = field(repr=False)
    outcome: str  # "ok" | "not_found" | "empty_question"
    passages: list[Passage] = field(default_factory=list, repr=False)
    warnings: list[str] = field(default_factory=list, repr=False)
    retrieval_ms: int = 0
    filters: int = 0


def to_passages(result: RetrievalResult) -> list[Passage]:
    return [
        Passage(source_id=p.label, text=p.text, source=SourceRef.from_passage(p, with_text=False))
        for p in result.passages
    ]


class ArchiveContextProvider:
    def __init__(self, retrieval: RetrievalProvider) -> None:
        self._retrieval = retrieval

    async def passages(self, user: UserContext, query: str) -> list[Passage]:
        """``ContextProvider`` form: no filters, the query as it is."""
        result = await self._retrieval.retrieve(user, query, {})
        return to_passages(result) if result.outcome == "ok" else []

    async def fetch(self, user: UserContext, text: str) -> ArchiveContext:
        """Read the filters, search, and hand over the clean question plus its passages.

        Retrieval errors are not caught here: no archive context means no draft (D13).
        """
        parsed = parse_question(text)
        if not parsed.question:
            return ArchiveContext("", "empty_question", warnings=parsed.warnings)
        result = await self._retrieval.retrieve(user, parsed.question, parsed.filters)
        outcome = "ok" if result.outcome == "ok" and result.passages else "not_found"
        return ArchiveContext(
            parsed.question,
            outcome,
            to_passages(result) if outcome == "ok" else [],
            parsed.warnings,
            result.retrieval_ms,
            len(parsed.filters),
        )


_FIELDS = (
    "label", "rel_path", "file_type", "page_start", "page_end", "section_title", "paragraph",
    "paragraph_end",
)  # fmt: skip


def sources_to_json(refs: list[SourceRef]) -> str:
    return json.dumps(
        [{name: getattr(ref, name) for name in _FIELDS} for ref in refs],
        ensure_ascii=False, separators=(",", ":"),
    )  # fmt: skip


def sources_from_json(raw: str) -> dict[str, SourceRef]:
    """Label -> source; an empty or unreadable snapshot gives no sources (no citation passes)."""
    if not raw:
        return {}
    try:
        items = json.loads(raw)
        return {str(i["label"]): SourceRef(**{k: i[k] for k in _FIELDS}) for i in items}
    except (ValueError, KeyError, TypeError):
        return {}


def legend_lines(sources: Mapping[str, SourceRef]) -> list[str]:
    """Local legend of the preview: ``S1 → path, pag. 3`` (D12). Never in the payload."""
    return [f"{label} → {format_source(ref)}" for label, ref in sources.items()]

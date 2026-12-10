"""Real archive context for `archivio-cloud-anonimizzato` (plan 009, step 12; D10-D13, INV-11).

The retriever is the one of the local archive (INV-8: the access pre-filter is inside the query).
Passages become ``Passage(source_id="S1", text=...)``; where each one comes from is kept apart in
``Passage.source`` and saved encrypted with the draft. Logs: nothing here logs.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from llw_core.auth import UserContext
from llw_core.chat.schemas import ChatMessage
from llw_core.cloud.allowlist import AllowlistError, CloudAllowlist, overlaps
from llw_core.cloud.context import Passage
from llw_core.errors import CoreError, ErrorCode
from llw_core.rag.citations import SourceRef, format_source
from llw_core.rag.practice_state import choice_message, practice_header, resolve
from llw_core.rag.query_filters import EMPTY_QUESTION_MESSAGE, parse_question
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope
from llw_core.rag.service import RetrievalProvider

BLOCKED_TEXT = (
    "Nessuna pratica è abilitata all'invio al cloud: nessun dato è stato preparato. "
    "Chiedere all'amministratore di indicare le pratiche abilitate."
)
NOT_ALLOWED_TEXT = (
    "La pratica indicata non è abilitata all'invio al cloud: nessun dato è stato preparato. "
    "Usare «archivio-locale» oppure indicare una pratica abilitata."
)


@dataclass(frozen=True)
class ArchiveContext:
    """What the draft needs from the archive for one question."""

    question: str = field(repr=False)
    # "ok" | "not_found" | "empty_question" | "choice" | "blocked" | "not_allowed"
    outcome: str
    passages: list[Passage] = field(default_factory=list, repr=False)
    warnings: list[str] = field(default_factory=list, repr=False)
    retrieval_ms: int = 0
    filters: int = 0
    # Plan 010: first line of the preview in a practice (local only), the local text of the
    # answers that make no draft, and enumerated facts for the log.
    practice_header: str = field(default="", repr=False)
    early_text: str = field(default="", repr=False)
    practice: str = "none"
    practice_candidates: int = 0
    relevance_path: str = "none"


def to_passages(result: RetrievalResult) -> list[Passage]:
    return [
        Passage(source_id=p.label, text=p.text, source=SourceRef.from_passage(p, with_text=False))
        for p in result.passages
    ]


class ArchiveContextProvider:
    def __init__(
        self, retrieval: RetrievalProvider, allowlist: CloudAllowlist | None = None
    ) -> None:
        self._retrieval = retrieval
        self._allowlist = allowlist

    async def passages(self, user: UserContext, query: str) -> list[Passage]:
        """``ContextProvider`` form: no filters, the query as it is."""
        result = await self._retrieval.retrieve(user, query, {})
        return to_passages(result) if result.outcome == "ok" else []

    async def fetch(
        self, user: UserContext, text: str, messages: Sequence[ChatMessage] = ()
    ) -> ArchiveContext:
        """Read the filters and the practice, search, hand over the clean question and passages.

        Retrieval errors are not caught here: no archive context means no draft (D13). With an
        allowlist (D18) the search is always restricted to the listed prefixes inside the query,
        whatever the practice or the history say; no list means no archive in the cloud.
        """
        parsed = parse_question(text)
        allowed: tuple[str, ...] | None = None
        if self._allowlist is not None:
            try:
                allowed = self._allowlist.load()
            except AllowlistError:
                raise CoreError(ErrorCode.CLOUD_ALLOWLIST_UNREADABLE) from None
            if not allowed:
                return ArchiveContext(
                    "", "blocked", early_text=BLOCKED_TEXT, practice="not_allowed"
                )
        context = await self._retrieval.practice_context()
        resolution = resolve(messages, parsed, context.matcher)
        notes = "".join(f"{w}\n\n" for w in (*parsed.warnings, *resolution.warnings))
        seen: dict[str, Any] = {
            "practice": resolution.source,
            "practice_candidates": resolution.candidate_count,
        }
        if resolution.source in ("ambiguous", "too_many"):
            listing = choice_message(resolution.candidates) + "\n\n" + notes.rstrip()
            return ArchiveContext("", "choice", early_text=listing, **seen)
        node = resolution.node
        if allowed is not None and node is not None and not overlaps(node.path, allowed):
            line = practice_header(node)
            return ArchiveContext(
                "", "not_allowed", early_text=line + notes + NOT_ALLOWED_TEXT,
                practice="not_allowed", practice_candidates=1,
            )  # fmt: skip
        line = practice_header(node)
        if not parsed.question:
            return ArchiveContext(
                "", "empty_question", early_text=line + notes + EMPTY_QUESTION_MESSAGE, **seen
            )
        scope = RetrievalScope(
            rel_prefix=node.path if node else None,
            rel_prefixes_any=allowed,
            practice_terms=resolution.terms,
            established=node is not None,
            file_matcher=context.files,
        )
        result = await self._retrieval.retrieve(user, parsed.question, parsed.filters, scope)
        outcome = "ok" if result.outcome == "ok" and result.passages else "not_found"
        return ArchiveContext(
            parsed.question,
            outcome,
            to_passages(result) if outcome == "ok" else [],
            [*parsed.warnings, *resolution.warnings],
            result.retrieval_ms,
            len(parsed.filters),
            practice_header=line.strip(),
            early_text=line + notes if outcome == "not_found" else "",
            relevance_path=result.relevance_path,
            **seen,
        )


_FIELDS = (
    "label", "rel_path", "file_type", "page_start", "page_end", "section_title", "paragraph",
    "paragraph_end",
)  # fmt: skip


def sources_to_json(refs: list[SourceRef], practice: str = "") -> str:
    """Snapshot kept with the draft: the sources and, in a practice, its header line (plan 010).

    Without a practice the format is the plain list of plan 009 (older drafts stay readable).
    """
    items = [{name: getattr(ref, name) for name in _FIELDS} for ref in refs]
    data: object = {"practice": practice, "sources": items} if practice else items
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _items(raw: str) -> tuple[list[dict[str, object]], str]:
    data = json.loads(raw)
    if isinstance(data, dict):
        return list(data["sources"]), str(data.get("practice", ""))
    return list(data), ""


def sources_from_json(raw: str) -> dict[str, SourceRef]:
    """Label -> source; an empty or unreadable snapshot gives no sources (no citation passes)."""
    if not raw:
        return {}
    try:
        items, _ = _items(raw)
        return {str(i["label"]): SourceRef(**{k: i[k] for k in _FIELDS}) for i in items}  # type: ignore[arg-type]
    except (ValueError, KeyError, TypeError):
        return {}


def practice_from_json(raw: str) -> str:
    """Header line of the practice of the draft ("" when none or unreadable)."""
    if not raw:
        return ""
    try:
        return _items(raw)[1]
    except (ValueError, KeyError, TypeError):
        return ""


def legend_lines(sources: Mapping[str, SourceRef]) -> list[str]:
    """Local legend of the preview: ``S1 → path, pag. 3`` (D12). Never in the payload."""
    return [f"{label} → {format_source(ref)}" for label, ref in sources.items()]

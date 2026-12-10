"""Verified citations (plan 009, step 10; D7, D8, INV-9, F-44, F-45).

The model cites ``[S1]``..``[Sn]``. The filter accepts only labels of passages supplied for that
question, renumbers them ``[1]``, ``[2]`` in order of first appearance and appends the sources
(file and page, or section and paragraph). Everything else that looks like a citation is removed
and counted: unknown labels and bare numbers such as ``[3]``, which could pass for a verified
citation. Forms that are not recognised at all (``(S1)``, ``S1``) stay as plain text and are never
turned into citations. Lexical overlap is computed but only returned (D8). Nothing here logs.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from llw_core.rag.retrieve import RetrievedPassage

WARNING_NO_VALID_CITATION: Final = (
    "La risposta non contiene citazioni verificabili: controllarla sui documenti."
)
SOURCES_HEADER: Final = "\n\nFonti:\n"

_CITATION = re.compile(r"\[(?:S\d{1,3}(?:\s*,\s*S\d{1,3})*|\d{1,3})\]")
_LABEL = re.compile(r"S\d{1,3}")
_LABEL_FORM = re.compile(r"\[S\d{1,3}(?:\s*,\s*S\d{1,3})*\]")
_HOLDABLE = frozenset("[S0123456789, ")
_WORD = re.compile(r"\w{4,}")


def strip_labels(text: str) -> str:
    """Remove every ``[Sn]`` form: a stored turn must not carry labels of a past question."""
    return _LABEL_FORM.sub("", text)


def removed_warning(count: int) -> str:
    if count == 1:
        return "1 citazione non verificabile è stata rimossa."
    return f"{count} citazioni non verificabili sono state rimosse."


@dataclass(frozen=True)
class SourceRef:
    """Provenance of a passage: all the filter and the "Fonti" section need."""

    label: str
    rel_path: str = field(repr=False)
    file_type: str
    page_start: int | None
    page_end: int | None
    section_title: str = field(repr=False, default="")
    paragraph: int | None = None
    paragraph_end: int | None = None
    text: str = field(repr=False, default="", compare=False)  # only for the lexical overlap

    @classmethod
    def from_passage(cls, p: RetrievedPassage, with_text: bool = True) -> "SourceRef":
        return cls(
            label=p.label, rel_path=p.rel_path, file_type=p.file_type, page_start=p.page_start,
            page_end=p.page_end, section_title=p.section_title, paragraph=p.paragraph,
            paragraph_end=p.paragraph_end, text=p.text if with_text else "",
        )  # fmt: skip


def _span(prefix_one: str, prefix_many: str, start: int, end: int | None) -> str:
    if end is None or end == start:
        return f"{prefix_one} {start}"
    return f"{prefix_many} {start}-{end}"


def format_source(ref: SourceRef) -> str:
    parts = [ref.rel_path]
    if ref.page_start is not None:
        parts.append(_span("pag.", "pagg.", ref.page_start, ref.page_end))
    else:
        if ref.section_title:
            parts.append(f"sezione «{ref.section_title}»")
        if ref.paragraph is not None:
            parts.append(_span("par.", "parr.", ref.paragraph, ref.paragraph_end))
    return ", ".join(parts)


def lexical_overlap(sentence: str, passage_text: str) -> float:
    """Share of the sentence's words (4+ letters) found in the passage; informative only (D8)."""
    words = set(_WORD.findall(sentence.lower()))
    if not words:
        return 0.0
    return len(words & set(_WORD.findall(passage_text.lower()))) / len(words)


class CitationFilter:
    """Incremental filter: ``feed`` safe text as it streams, ``finish`` the tail."""

    MAX_HELD: Final = 32

    def __init__(self, sources: Mapping[str, SourceRef]) -> None:
        self._sources = dict(sources)
        self._held = ""
        self._numbers: dict[str, int] = {}  # label -> displayed number, in first-appearance order
        self._segment = ""
        self.valid = 0
        self.removed = 0
        self.shown_labels: list[str] = []  # valid labels in order of appearance (repeats kept)
        self.overlaps: list[float] = []

    @property
    def held_chars(self) -> int:
        return len(self._held)

    def feed(self, fragment: str) -> str:
        return self._process(self._held + fragment, final=False)

    def finish(self) -> str:
        out = self._process(self._held, final=True)
        if self._numbers:
            rows = [
                f"[{n}] {format_source(self._sources[label])}" for label, n in self._numbers.items()
            ]
            out += SOURCES_HEADER + "\n".join(rows)
        if self.removed:
            out += "\n\n" + removed_warning(self.removed)
        if self._sources and not self._numbers:
            out += "\n\n" + WARNING_NO_VALID_CITATION
        return out

    # internals -------------------------------------------------------------------------------

    def _process(self, text: str, final: bool) -> str:
        out: list[str] = []
        pos = 0
        self._held = ""

        def plain(piece: str) -> None:
            out.append(piece)
            self._segment = (self._segment + piece)[-2000:]

        while True:
            start = text.find("[", pos)
            if start < 0:
                plain(text[pos:])
                break
            plain(text[pos:start])
            rest = text[start:]
            close = rest.find("]")
            if close >= 0:
                candidate = rest[: close + 1]
                if _CITATION.fullmatch(candidate):
                    out.append(self._replace(candidate))
                    pos = start + close + 1
                else:
                    plain("[")
                    pos = start + 1
                continue
            holdable = (
                not final
                and len(rest) <= self.MAX_HELD
                and "[" not in rest[1:]
                and all(c in _HOLDABLE for c in rest)
            )
            if holdable:
                self._held = rest
                break
            plain("[")
            pos = start + 1
        return "".join(out)

    def _replace(self, token: str) -> str:
        labels = _LABEL.findall(token)
        if not labels:  # a bare number: not something the core can have supplied
            self.removed += 1
            return ""
        shown: list[str] = []
        for label in labels:
            ref = self._sources.get(label)
            if ref is None:
                self.removed += 1
                continue
            number = self._numbers.setdefault(label, len(self._numbers) + 1)
            self.valid += 1
            self.shown_labels.append(label)
            self.overlaps.append(lexical_overlap(self._segment, ref.text))
            self._segment = ""
            shown.append(f"[{number}]")
        return "".join(shown)

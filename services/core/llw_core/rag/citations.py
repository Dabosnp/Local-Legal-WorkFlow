"""Verified citations (plan 009, step 10; D7, D8, INV-9, F-44, F-45; review round 1).

The model cites ``[S1]``..``[Sn]``. The filter accepts only labels of passages supplied for that
question, renumbers them ``[1]``, ``[2]`` in order of first appearance and appends the sources
(file and page, or section and paragraph). One grammar decides what looks like a citation: any
bracket group, ASCII or full width, made only of digits, ``S``, ``^``, spaces and the separators
``, ; - –`` with at least one digit. A group of valid labels (``[S1]``, ``[S1, S3]``) is
renumbered label by label; every other group (``[3]``, ``[1, 1]``, ``[2-3]``, ``[^3]``, unknown
labels) is removed and counted, because it could pass for a verified citation. Forms outside the
grammar (``(S1)``, ``S1``, ``[art. 5]``) stay as plain text and are never turned into citations.
The same grammar serves streaming, single block, cloud approval and the check of the passages.
Lexical overlap is computed but only returned (D8). Nothing here logs.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from llw_core.rag.retrieve import RetrievedPassage

WARNING_NO_VALID_CITATION: Final = (
    "La risposta non contiene citazioni verificabili: controllarla sui documenti."
)
# The header says who wrote the section: a passage cannot make the model imitate it (review).
SOURCES_HEADER: Final = "\n\nFonti verificate dal sistema:\n"

_OPEN = "[\uff3b"
_CLOSE = "]\uff3d"
_BODY_CHARS = frozenset("S\uff33^,;-\u2013\uff0c\uff1b")
MAX_GROUP: Final = 4096  # a longer bracket group is not a marker: plain text in every mode
_VALID_GROUP = re.compile(r"\[S[0-9]{1,3}(?:\s*,\s*S[0-9]{1,3})*\]")
_LABEL = re.compile(r"S[0-9]{1,3}")
# Markers anywhere in a text (for the checks and the neutralization of passages).
MARKER_GROUP = re.compile(
    r"[\[\uff3b](?=[^\]\uff3d]*\d)[\d\sS\uff33^,;\-\u2013\uff0c\uff1b]*[\]\uff3d]"
)
_LABEL_FORM = MARKER_GROUP
_WORD = re.compile(r"\w{4,}")


def _is_body_char(c: str) -> bool:
    return c.isspace() or c.isdigit() or c in _BODY_CHARS


def contains_marker(text: str) -> bool:
    """True when ``text`` holds anything the citation grammar would treat as a marker."""
    return MARKER_GROUP.search(text) is not None


def neutralize_markers(text: str) -> str:
    """Replace the brackets of every marker with parentheses: a passage cannot fake a label."""
    return MARKER_GROUP.sub(lambda m: "(" + m.group(0)[1:-1] + ")", text)


def strip_labels(text: str) -> str:
    """Remove every marker: a stored turn must not carry labels of a past question."""
    return MARKER_GROUP.sub("", text)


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

    MAX_HELD: Final = MAX_GROUP  # an open group is held (never emitted raw) up to this size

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
            start = _next_open(text, pos)
            if start < 0:
                plain(text[pos:])
                break
            plain(text[pos:start])
            end, state = _scan_group(text, start)
            if state == "open":  # only grammar characters so far, no closing bracket yet
                if final:
                    plain(text[start])
                    pos = start + 1
                    continue
                self._held = text[start:]
                break
            if state == "group":
                out.append(self._replace(text[start : end + 1]))
                pos = end + 1
            else:  # not a marker: the bracket is plain text
                plain(text[start])
                pos = start + 1
        return "".join(out)

    def _replace(self, token: str) -> str:
        if not _VALID_GROUP.fullmatch(token):
            self.removed += 1  # numeric, malformed, full width or mixed: never shown
            return ""
        shown: list[str] = []
        for label in _LABEL.findall(token):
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


def _next_open(text: str, pos: int) -> int:
    hits = [i for i in (text.find(c, pos) for c in _OPEN) if i >= 0]
    return min(hits) if hits else -1


def _scan_group(text: str, start: int) -> tuple[int, str]:
    """Classify the bracket at ``start``: ``group`` (with the index of its closing bracket),
    ``open`` (grammar characters up to the end of ``text``, may still become a group) or
    ``plain`` (not a marker)."""
    limit = min(len(text), start + MAX_GROUP)
    digit = False
    for i in range(start + 1, limit):
        c = text[i]
        if c in _CLOSE:
            return (i, "group") if digit else (i, "plain")
        if not _is_body_char(c):
            return (i, "plain")
        digit = digit or c.isdigit()
    if limit - start >= MAX_GROUP:
        return (limit, "plain")  # longer than any group we recognise
    return (limit, "open")

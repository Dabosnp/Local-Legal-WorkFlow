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
import unicodedata
from collections.abc import Iterator, Mapping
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
_BODY_CHARS = frozenset("S\uff33^,;-\u2013\uff0c\uff1b\u2212")
MAX_GROUP: Final = 4096  # a longer bracket group is not a marker: plain text in every mode
_VALID_GROUP = re.compile(r"\[S[0-9]{1,3}(?:\s*,\s*S[0-9]{1,3})*\]")
_LABEL = re.compile(r"S[0-9]{1,3}")
_OPENER = re.compile(r"\\?[\[\uff3b]")  # a bracket, with a backslash before it as part of it
_WORD = re.compile(r"\w{4,}")
# A label written as plain text (`S1`, `(S1)`): diagnostic only, never turned into a citation.
_BARE_LABEL = re.compile(r"(?<!\w)S[0-9]{1,3}(?!\w)")


def _is_body_char(c: str) -> bool:
    """Characters allowed inside a marker: digits, S, ^, spaces, separators, dashes (any Pd and
    U+2212) and invisible format characters (category Cf, including U+00AD)."""
    if c.isspace() or c.isdigit() or c in _BODY_CHARS:
        return True
    return unicodedata.category(c) in ("Cf", "Pd")


def _scan_group(text: str, opener: int) -> tuple[int, str]:
    """Classify the bracket at ``opener``: ``group`` (with the index of the closing bracket),
    ``open`` (grammar characters up to the end of ``text``: it may still become a group) or
    ``plain`` (not a marker). Linear and bounded by ``MAX_GROUP`` characters."""
    n = len(text)
    limit = min(n, opener + MAX_GROUP)
    digit = False
    i = opener + 1
    while i < limit:
        c = text[i]
        if c in _CLOSE:
            return (i, "group") if digit else (i, "plain")
        if c == "\\":  # a backslash is part of the marker only right before a closing bracket
            if i + 1 >= n:
                return (i, "open") if limit == n else (limit, "plain")
            if text[i + 1] not in _CLOSE:
                return (i, "plain")
        elif not _is_body_char(c):
            return (i, "plain")
        else:
            digit = digit or c.isdigit()
        i += 1
    if limit - opener >= MAX_GROUP:
        return (limit, "plain")  # longer than any group we recognise
    return (limit, "open")


def _groups(text: str) -> Iterator[tuple[int, int, int]]:
    """Complete marker groups of ``text`` as ``(start, opener, closer)``, in order, linear."""
    pos = 0
    while True:
        m = _OPENER.search(text, pos)
        if m is None:
            return
        opener = m.end() - 1
        end, state = _scan_group(text, opener)
        if state == "group":
            yield m.start(), opener, end
            pos = end + 1
        else:
            pos = opener + 1


def contains_marker(text: str) -> bool:
    """True when ``text`` holds anything the citation grammar would treat as a marker."""
    return next(_groups(text), None) is not None


def neutralize_markers(text: str) -> str:
    """Replace the brackets of every marker with parentheses: a passage cannot fake a label."""
    out: list[str] = []
    pos = 0
    for start, opener, closer in _groups(text):
        out.append(text[pos:start])
        out.append("(" + text[opener + 1 : closer].removesuffix("\\") + ")")
        pos = closer + 1
    out.append(text[pos:])
    return "".join(out)


def strip_labels(text: str) -> str:
    """Remove every marker: a stored turn must not carry labels of a past question."""
    out: list[str] = []
    pos = 0
    for start, _, closer in _groups(text):
        out.append(text[pos:start])
        pos = closer + 1
    out.append(text[pos:])
    return "".join(out)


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
        self._after_citation = False  # the last thing emitted was a verified citation
        self.valid = 0
        self.removed = 0
        self.removed_numeric = 0  # `[3]`, `[1, 1]`, `[2-3]`, malformed groups (plan 010, D13)
        self.removed_unknown_label = 0  # `[S9]`: a label of no passage supplied
        self._plain: list[str] = []  # text outside the markers, only to count bare labels
        self.shown_labels: list[str] = []  # valid labels in order of appearance (repeats kept)
        self.overlaps: list[float] = []

    @property
    def bare_labels(self) -> int:
        """Labels left as plain text (`S1`, `(S1)`): informative, never shown as citations."""
        return len(_BARE_LABEL.findall("".join(self._plain)))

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
            if not piece:
                return
            if self._after_citation:
                self._after_citation = False
                if piece[0] == "(":  # `[1](url)` would be a Markdown link on a verified number
                    piece = " " + piece
            out.append(piece)
            self._plain.append(piece)
            self._segment = (self._segment + piece)[-2000:]

        while True:
            m = _OPENER.search(text, pos)
            if m is None:
                tail = text[pos:]
                if not final and tail.endswith("\\"):  # may be the backslash of `\[3\]`
                    plain(tail[:-1])
                    self._held = "\\"
                else:
                    plain(tail)
                break
            plain(text[pos : m.start()])
            opener = m.end() - 1
            end, state = _scan_group(text, opener)
            if state == "open":  # only grammar characters so far, no closing bracket yet
                if final:
                    plain(text[m.start() : opener + 1])
                    pos = opener + 1
                    continue
                self._held = text[m.start() :]
                break
            if state == "group":
                self._plain.append("\0")  # a marker never joins the text around it
                replaced = self._replace(text[m.start() : end + 1])
                if replaced:
                    out.append(replaced)
                    self._after_citation = True
                pos = end + 1
            else:  # not a marker: the bracket is plain text
                plain(text[m.start() : opener + 1])
                pos = opener + 1
        return "".join(out)

    def _replace(self, token: str) -> str:
        if not _VALID_GROUP.fullmatch(token):
            self.removed += 1  # numeric, malformed, full width or mixed: never shown
            self.removed_numeric += 1
            return ""
        shown: list[str] = []
        for label in _LABEL.findall(token):
            ref = self._sources.get(label)
            if ref is None:
                self.removed += 1
                self.removed_unknown_label += 1
                continue
            number = self._numbers.setdefault(label, len(self._numbers) + 1)
            self.valid += 1
            self.shown_labels.append(label)
            self.overlaps.append(lexical_overlap(self._segment, ref.text))
            self._segment = ""
            shown.append(f"[{number}]")
        return "".join(shown)

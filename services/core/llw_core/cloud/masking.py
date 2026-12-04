"""Manual correction of a draft's masking (F-12): add or remove pseudonyms.

Pure functions, no logging. The first message (the fixed system prompt) is never touched.
Errors carry no value: `MaskingError` has a fixed message.
"""

import re
from dataclasses import dataclass, field

from llw_core.cloud.anonymizer_client import TOKEN
from llw_core.cloud.store import MappingRow

TYPES = (
    "CF",
    "PIVA",
    "IBAN",
    "RG",
    "TARGA",
    "TELEFONO",
    "EMAIL",
    "DATA_NASCITA",
    "PERSONA",
    "SOCIETA",
    "INDIRIZZO",
)


class MaskingError(Exception):
    def __init__(self) -> None:
        super().__init__("invalid masking request")


@dataclass(frozen=True)
class AddItem:
    text: str = field(repr=False)
    type: str


@dataclass(frozen=True)
class MaskResult:
    messages: list[dict[str, str]] = field(repr=False)
    new_mappings: list[MappingRow]
    unmasked: list[str] = field(repr=False)
    counts: dict[str, int]
    added: int
    removed: int


def count_tokens(messages: list[dict[str, str]], mapping: list[MappingRow]) -> dict[str, int]:
    kinds = {m.pseudonym: m.type for m in mapping}
    seen: set[str] = set()
    for message in messages[1:]:
        seen.update(match.group(0) for match in TOKEN.finditer(message["content"]))
    counts: dict[str, int] = {}
    for token in sorted(seen):
        if token in kinds:
            counts[kinds[token]] = counts.get(kinds[token], 0) + 1
    return counts


def _replace_outside_tokens(
    text: str, pattern: re.Pattern[str], replacement: str
) -> tuple[str, int]:
    out: list[str] = []
    total = 0
    pos = 0
    for token in TOKEN.finditer(text):
        part, n = pattern.subn(lambda _m: replacement, text[pos : token.start()])
        out.append(part)
        out.append(token.group(0))
        total += n
        pos = token.end()
    part, n = pattern.subn(lambda _m: replacement, text[pos:])
    out.append(part)
    return "".join(out), total + n


def _next_pseudonym(kind: str, mapping: list[MappingRow]) -> str:
    numbers = [
        int(m.pseudonym[len(kind) + 2 : -1])
        for m in mapping
        if m.type == kind and m.pseudonym.startswith(f"[{kind}_")
    ]
    return f"[{kind}_{max(numbers, default=0) + 1}]"


def apply_masking(
    messages: list[dict[str, str]],
    mapping: list[MappingRow],
    unmasked: list[str],
    add: list[AddItem],
    remove: list[str],
) -> MaskResult:
    out = [dict(m) for m in messages]
    known = list(mapping)
    new: list[MappingRow] = []
    free = list(unmasked)
    added = removed = 0
    values = {m.pseudonym: m.value for m in known}

    for token in remove:
        if token not in values or TOKEN.fullmatch(token) is None:
            raise MaskingError
        hits = 0
        for message in out[1:]:
            parts: list[str] = []
            pos = 0
            text = message["content"]
            for match in TOKEN.finditer(text):
                parts.append(text[pos : match.start()])
                if match.group(0) == token:
                    parts.append(values[token])
                    hits += 1
                else:
                    parts.append(match.group(0))
                pos = match.end()
            parts.append(text[pos:])
            message["content"] = "".join(parts)
        if hits == 0:
            raise MaskingError
        if values[token] not in free:
            free.append(values[token])
        removed += 1

    for item in add:
        if item.type not in TYPES or not item.text.strip() or TOKEN.search(item.text):
            raise MaskingError
        pattern = re.compile(r"(?<!\w)" + re.escape(item.text) + r"(?!\w)", re.IGNORECASE)
        existing = next(
            (
                m
                for m in known
                if m.type == item.type and m.value.casefold() == item.text.casefold()
            ),
            None,
        )
        pseudonym = existing.pseudonym if existing else _next_pseudonym(item.type, known)
        hits = 0
        for message in out[1:]:
            message["content"], n = _replace_outside_tokens(message["content"], pattern, pseudonym)
            hits += n
        if hits == 0:
            raise MaskingError
        if existing is None:
            row = MappingRow(pseudonym, item.type, item.text)
            known.append(row)
            new.append(row)
            values[pseudonym] = item.text
        free = [v for v in free if v.casefold() != item.text.casefold()]
        added += 1

    return MaskResult(out, new, free, count_tokens(out, known), added, removed)


def repseudonymize(text: str, mapping: list[MappingRow], unmasked: list[str]) -> str:
    """Put back the pseudonym of every value the author unmasked (F-12 remove).

    Used before a turn is stored in the history, so that a later draft never carries a value
    the author consented to send only in an earlier draft (INV-1).
    """
    free = {v.casefold() for v in unmasked}
    rows = sorted((m for m in mapping if m.value.casefold() in free), key=lambda m: -len(m.value))
    for row in rows:
        # No word boundaries on purpose: a value glued to word characters is still re-masked
        # (over-masking is harmless here; check_no_leftover keeps its own matching).
        pattern = re.compile(re.escape(row.value), re.IGNORECASE)
        text, _ = _replace_outside_tokens(text, pattern, row.pseudonym)
    return text

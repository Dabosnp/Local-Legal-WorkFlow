"""Email and telephone rules."""

import re

from llw_anonymizer.entities import EntityType, Span

_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.){1,8}[A-Za-z]{2,24}"
    r"(?![A-Za-z0-9-])"
)

_SEP = r"[ ./-]?"
_PHONE = re.compile(
    r"(?<![A-Za-z0-9])(?<![0-9][.,/-])"
    r"(?P<prefix>(?:\(\+39\)|\+39|00\s?39)[ .-]?)?"
    rf"(?P<core>3(?:{_SEP}[0-9]){{8,9}}|0(?:{_SEP}[0-9]){{5,10}})"
    r"(?![A-Za-z0-9])"
)
# Non-Italian numbers (D5): recognized ONLY next to a keyword.
_FOREIGN = re.compile(
    r"(?<![A-Za-z0-9])(?<![0-9][.,/-])(?:\+(?!39)|00(?!39))[0-9]{1,3}"
    rf"(?:{_SEP}[0-9]){{6,12}}(?![A-Za-z0-9])"
)
_TYPICAL_FIXED = re.compile(r"0[0-9]{1,3}[ ./-][0-9]{4,8}")
_KEYWORD = re.compile(
    r"(?<![A-Za-z])(?:tel(?:\.|efono|efonico)?|cell(?:\.|ulare)?|fax|mob(?:ile)?|recapito|utenza)"
    r"(?![a-zà-ù])",
    re.IGNORECASE,
)
_KEYWORD_WINDOW = 25
_EXCLUDED_BEFORE = ("€", "prot.", "art.", "artt.", "euro")
# "n." is a number label: it excludes the candidate only without a phone keyword (see below).
_NUMBER_LABELS = ("n.", "n°", "nr.")

SCORE_EMAIL = 1.0
SCORE_PHONE_KEYWORD = 1.0
SCORE_PHONE_TYPICAL = 0.9


def find_emails(text: str) -> list[Span]:
    return [Span(EntityType.EMAIL, m.start(), m.end(), SCORE_EMAIL) for m in _EMAIL.finditer(text)]


def _excluded_by_context(text: str, start: int, has_keyword: bool) -> bool:
    before = text[max(0, start - 8) : start].rstrip().lower()
    if before.endswith(_EXCLUDED_BEFORE):
        return True
    return not has_keyword and before.endswith(_NUMBER_LABELS)


def _keyword_before(text: str, start: int) -> bool:
    return _KEYWORD.search(text, max(0, start - _KEYWORD_WINDOW), start) is not None


def _is_typical(core: str) -> bool:
    digits = [c for c in core if c.isdigit()]
    if core[0] == "3":
        return len(digits) == 10
    return _TYPICAL_FIXED.fullmatch(core) is not None


def find_phones(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _PHONE.finditer(text):
        start = match.start()
        has_keyword = _keyword_before(text, start)
        if _excluded_by_context(text, start, has_keyword):
            continue
        if has_keyword:
            score = SCORE_PHONE_KEYWORD
        elif match.group("prefix") or _is_typical(match.group("core")):
            score = SCORE_PHONE_TYPICAL
        else:
            continue
        spans.append(Span(EntityType.TELEFONO, start, match.end(), score))
    for match in _FOREIGN.finditer(text):
        start = match.start()
        has_keyword = _keyword_before(text, start)
        if _excluded_by_context(text, start, has_keyword):
            continue
        if has_keyword:
            spans.append(Span(EntityType.TELEFONO, start, match.end(), SCORE_PHONE_KEYWORD))
    return spans

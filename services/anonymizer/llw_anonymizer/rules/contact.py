"""Email and telephone rules."""

import re

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.tables import column_header

_EMAIL = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.){1,8}[A-Za-z]{2,24}"
    r"(?![A-Za-z0-9-])"
)

# A line break (with an optional hyphen) may split a number: accepted only with a keyword.
_SEP = r"(?:[ ./-]|-?\n)?"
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
    r"(?<![A-Za-z])(?:tel(?:\.|efono|efonico|efonat[a-z]*)?|cell(?:\.|ulare)?|fax|mob(?:ile)?"
    r"|recapito|utenza|abit\.|phone|office|portable|(?:al|dal)\s+numero|rispond[a-z]*\s+al"
    # Other languages ("Contact:", "Kontakt:", "tél.") and a preposition right before the number
    # (the search window ends at the number: "al +43 512 ...", "au +33 4 ...").
    r"|contact(?:o|to)?|kontakt|handy|t[eé]l[eé]phone|t[eé]l\.|(?:al|au|dal)(?=\s*$))"
    r"(?![a-zà-ù])",
    re.IGNORECASE,
)
# "utenza elettrica", "utenza gas POD": a utility contract, not a telephone line (D13).
_UTILITY = re.compile(r"elettric|gas|luce|pod|pdr|acqua|idric", re.IGNORECASE)
_UTILITY_WINDOW = 20
_KEYWORD_WINDOW = 25
# Foreign numbers are long: the keyword may be a little farther ("tel. +49 ..., per il 3 +41").
_FOREIGN_KEYWORD_WINDOW = 40
_EXCLUDED_BEFORE = ("€", "prot.", "art.", "artt.", "euro")
# "n." is a number label: it excludes the candidate only without a phone keyword (see below).
_NUMBER_LABELS = ("n.", "n°", "nr.")
# Labels of serial numbers, meters and records: they exclude a candidate unless a phone keyword
# comes after them ("matricola 3471209855", "n. di protocollo della segnalazione e 02 1234 5678").
_NON_PHONE_LABEL = re.compile(
    r"(?<![A-Za-z])(?:matricol[a-z]*|matr\.|protocoll[a-z]*|serial[a-z]*|s/n|pod|pdr|contatore"
    r"|imei|codice|cod\.)(?![a-z])",
    re.IGNORECASE,
)
_NON_PHONE_WINDOW = 45
# A date ("30/10/2026 17:50") or a number with a year ("0033/2026") is not a phone.
_DATE_START = re.compile(r"[0-9]{1,2}[/.-][0-9]{1,2}[/.-][0-9]{2,4}")
_NUMBER_YEAR = re.compile(r"[0-9]{1,6}/(?:19|20)[0-9]{2}")
_PHONE_HEADER = re.compile(r"tel|cell|fax|phone|recapit", re.IGNORECASE)
# A second number right after an accepted one shares its keyword ("tel. A, per il 3 B").
_CHAIN_WINDOW = 30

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


def _keyword_end(text: str, start: int, window: int) -> int | None:
    """End of the last phone keyword in the window before ``start`` (utilities do not count)."""
    last: int | None = None
    for match in _KEYWORD.finditer(text, max(0, start - window), start):
        if match.group().lower() == "utenza" and _UTILITY.search(
            text, match.end(), min(start, match.end() + _UTILITY_WINDOW)
        ):
            continue
        last = match.end()
    return last


def _label_after_keyword(text: str, start: int, keyword_end: int | None) -> bool:
    """A serial, meter or record label sits between the keyword (if any) and the number."""
    last_label: int | None = None
    for match in _NON_PHONE_LABEL.finditer(text, max(0, start - _NON_PHONE_WINDOW), start):
        last_label = match.start()
    if last_label is None:
        return False
    return keyword_end is None or last_label >= keyword_end


def _chained(text: str, previous_end: int, start: int) -> bool:
    if previous_end < 0 or start - previous_end > _CHAIN_WINDOW:
        return False
    if start <= previous_end:
        return True  # overlaps an accepted number: same keyword
    between = text[previous_end:start]
    return "\n" not in between and ". " not in between


def _header_says_phone(text: str, start: int) -> bool:
    header = column_header(text, start)
    return header is not None and _PHONE_HEADER.search(header) is not None


def _is_typical(core: str) -> bool:
    digits = [c for c in core if c.isdigit()]
    if core[0] == "3":
        return len(digits) == 10
    return _TYPICAL_FIXED.fullmatch(core) is not None


def find_phones(text: str) -> list[Span]:
    candidates = [(m, False) for m in _PHONE.finditer(text)]
    candidates += [(m, True) for m in _FOREIGN.finditer(text)]
    candidates.sort(key=lambda c: (c[0].start(), c[0].end()))
    spans: list[Span] = []
    previous_end = -1
    for match, foreign in candidates:
        start = match.start()
        value = match.group()
        core = value if foreign else match.group("core")
        window = _FOREIGN_KEYWORD_WINDOW if foreign else _KEYWORD_WINDOW
        keyword_end = _keyword_end(text, start, window)
        has_keyword = (
            keyword_end is not None
            or _chained(text, previous_end, start)
            or _header_says_phone(text, start)
        )
        if _excluded_by_context(text, start, has_keyword):
            continue
        if _label_after_keyword(text, start, keyword_end):
            continue
        if _DATE_START.match(core):
            continue
        if has_keyword:
            score = SCORE_PHONE_KEYWORD
        elif "\n" in value or foreign or _NUMBER_YEAR.fullmatch(value):
            continue
        elif (match.group("prefix") or _is_typical(core)) and "\n" not in value:
            score = SCORE_PHONE_TYPICAL
        else:
            continue
        spans.append(Span(EntityType.TELEFONO, start, match.end(), score))
        previous_end = max(previous_end, match.end())
    return spans

"""From token predictions to entity spans (pure, no torch).

Steps: BIO aggregation; trimming of spaces and outer punctuation; extension to whole words
(a word half labeled is a leak); union of adjacent pieces of the same type; addresses glued to
their postcode, city and province, and a city alone dropped (D7); titles cut from persons (D7);
public bodies dropped from companies (D7); a score threshold per type.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.ner.labels import LabelMap, split_label

# Proposed in plan 006 (step 8); fixed on the dev corpus only at step 14.
DEFAULT_THRESHOLDS: Mapping[EntityType, float] = {
    EntityType.PERSONA: 0.5,
    EntityType.SOCIETA: 0.5,
    EntityType.INDIRIZZO: 0.5,
}

_TITLES = re.compile(
    r"(?:(?:avv|avvocat[oa]|dott|dott\.ssa|dottor|dottoressa|dr|sig|sig\.ra|sig\.na|signor|signora"
    r"|prof|prof\.ssa|professor|ing|geom|rag|arch|notaio|giudice|cons|isp|brig|mar|don|on|egr"
    r"|gent\.mo|gent\.ma|spett|ill\.mo|cav|comm|p\.i|per\.ind|ass\.\s?capo|teste)\.?\s+)+",
    re.IGNORECASE,
)
# Public bodies, courts, authorities and professional orders are not masked (D7).
_INSTITUTION = re.compile(
    r"(?:tribunale|corte|procura|prefettura|questura|comune|regione|provincia\s+di|ministero"
    r"|agenzia\s+delle|inps|inail|asl|ausl|camera\s+di\s+commercio|consiglio\s+(?:dell'ordine|di\s+stato)"
    r"|ordine\s+degli|garante|giudice\s+di\s+pace|cass\b|cass\.|cons\.\s?stato|tar\b|t\.a\.r\."
    r"|ufficio|carabinieri|polizia|guardia\s+di\s+finanza|vigili\s+del\s+fuoco|repubblica"
    r"|stato\s+italiano|conservatoria|catasto|archivio\s+notarile|cancelleria|squadra\s+mobile"
    r"|consorzio\s+di\s+bonifica|ats\b|asst\b|azienda\s+sanitaria|azienda\s+ospedaliera)",
    re.IGNORECASE,
)
# The same bodies as whole phrases in the text ("Agenzia delle Entrate", "Giudice di Pace di
# Milano"): a company span inside one of them is a piece of a public body, not a company.
_INSTITUTION_PHRASE = re.compile(
    rf"(?<![A-Za-zÀ-ÿ])(?i:{_INSTITUTION.pattern})(?:[ ](?:[A-ZÀ-Ý][\w'’]*|d[aei]|del|dell['’]"
    r"|della|delle|dei|degli|presso|il|la)){0,6}"
)
# Citation and register abbreviations that are never a company on their own.
_NOT_COMPANY = re.compile(r"(?:civ|pen|sez|cass|rgnr|r\.?g\.?[enl]?|nrg|lav|amm)\.?", re.IGNORECASE)
_OUTER = " \t\r\n,;:\"'«»“”‘’[]{}<>"
_ADDRESS_GAP = re.compile(r"[\s,()\-–/]{0,4}")
_LETTERS = re.compile(r"[^\W\d_]{2,}")
_LAST_TOKEN = re.compile(r"[^\s]+$")
_HYPHEN_BREAK = re.compile(r"-\n[a-zà-ÿ]+")
_HYPHEN_BREAK_BEFORE = re.compile(r"[A-Za-zÀ-ÿ]+-\n$")
_DOTLESS_FORMS = frozenset(
    {"srl", "srls", "spa", "snc", "sas", "sapa", "gmbh", "ag", "sa", "bv", "a/s", "ltd"}
)
# Words that are never a name on their own (particles and articles the model sometimes tags).
_PARTICLE_ONLY = frozenset(
    {
        "di",
        "de",
        "del",
        "della",
        "dello",
        "dei",
        "da",
        "dal",
        "dalla",
        "la",
        "lo",
        "il",
        "le",
        "van",
    }
)
# A surname (and maybe a first name) followed by initials is written like a person.
_SURNAME_INITIALS = re.compile(r"[A-ZÀ-Ý][\w'’-]+(?:[ ][A-ZÀ-Ý][\w'’-]+)?[ ](?:[A-Z]\.){1,3}")
# Public registers and chambers in other languages are not people.
_FOREIGN_REGISTRY = re.compile(
    r"(?i:kamer\s+van\s+koophandel|chamber\s+of\s+commerce|handelsregister|handelskammer"
    r"|registre\s+du\s+commerce|companies\s+house|registro\s+mercantil)"
)
# Words of trades and kinds of business: a "person" with one of them in a multi-word name is a
# business named after its owner.
_TRADE_WORDS = frozenset(
    {
        "costruzioni", "immobiliare", "trasporti", "servizi", "vini", "vino", "ristorante",
        "albergo", "hotel", "officina", "autofficina", "impianti", "elettrica", "elettrico",
        "idraulica", "meccanica", "carpenteria", "tipografia", "farmacia", "pasticceria",
        "service", "group", "holding", "trading", "logistica", "autotrasporti", "agenzia",
    }
)  # fmt: skip
_TRADE_STEMS = ("edil", "agri", "metal", "elettro", "termo", "idro", "autotrasp")


def _is_trade_word(word: str) -> bool:
    folded = word.casefold().strip(".,;:")
    return folded in _TRADE_WORDS or folded.startswith(_TRADE_STEMS)


_MERGE_GAP = re.compile(r"[ \t]{0,2}|\n|[ \t]?-\n")


@dataclass(frozen=True)
class TokenPrediction:
    """One token: character offsets in the text, model label and its probability."""

    start: int
    end: int
    label: str
    score: float


@dataclass
class _Piece:
    name: str
    start: int
    end: int
    scores: list[float]

    @property
    def score(self) -> float:
        return sum(self.scores) / len(self.scores)


def _aggregate(tokens: Sequence[TokenPrediction], labels: LabelMap) -> list[_Piece]:
    pieces: list[_Piece] = []
    current: _Piece | None = None
    for token in tokens:
        if token.end <= token.start:
            continue
        tag, name = split_label(token.label)
        known = name in labels.types or name in labels.context
        if tag == "O" or not known:
            current = None
            continue
        if tag == "I" and current is not None and current.name == name:
            current.end = token.end
            current.scores.append(token.score)
            continue
        current = _Piece(name, token.start, token.end, [token.score])
        pieces.append(current)
    return pieces


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start] in _OUTER + ".-)":
        start += 1
    while end > start and text[end - 1] in _OUTER:
        end -= 1
    if end > start and text[end - 1] == ")" and "(" not in text[start:end]:
        end -= 1
    return start, end


def _whole_words(text: str, start: int, end: int) -> tuple[int, int]:
    while start > 0 and text[start - 1].isalnum() and start < end:
        start -= 1
    while end < len(text) and text[end].isalnum() and end > start:
        end += 1
    # A word hyphenated at a line break is one word (LABELING.md).
    cont = _HYPHEN_BREAK.match(text, end)
    if cont is not None and end > start:
        end = cont.end()
    back = _HYPHEN_BREAK_BEFORE.search(text, max(0, start - 40), start)
    if back is not None and start < end:
        start = back.start()
    # The period of an abbreviation belongs to the entity ("S.r.l.", "Rossi M.", "& C.").
    if end < len(text) and text[end] == ".":
        last = _LAST_TOKEN.search(text, start, end)
        token = last.group() if last is not None else ""
        # Short lowercase abbreviations too ("soc. agr.", "soc. coop."); never a second period
        # after one already inside the span ("s.d.f." + sentence period) and never after a
        # legal form written without dots ("srl.": the period closes the sentence).
        if token.endswith(".") or token.casefold() in _DOTLESS_FORMS:
            pass
        elif "." in token or len(token) <= 2 or (token.islower() and len(token) <= 4):
            end += 1
    return start, end


def _clean(text: str, pieces: list[_Piece]) -> list[_Piece]:
    cleaned: list[_Piece] = []
    for piece in pieces:
        start, end = _trim(text, piece.start, piece.end)
        if start >= end:
            continue
        start, end = _whole_words(text, start, end)
        cleaned.append(_Piece(piece.name, start, end, piece.scores))
    return cleaned


def _join_same_type(
    text: str, spans: list[tuple[EntityType, int, int, list[float]]]
) -> list[tuple[EntityType, int, int, list[float]]]:
    spans.sort(key=lambda s: (s[1], s[2]))
    joined: list[tuple[EntityType, int, int, list[float]]] = []
    for type_, start, end, scores in spans:
        if joined:
            last_type, last_start, last_end, last_scores = joined[-1]
            gap = text[last_end:start] if start >= last_end else ""
            if last_type == type_ and (start < last_end or _MERGE_GAP.fullmatch(gap)):
                joined[-1] = (type_, last_start, max(end, last_end), last_scores + scores)
                continue
        joined.append((type_, start, end, scores))
    return joined


def _addresses(
    text: str, pieces: list[_Piece], labels: LabelMap
) -> list[tuple[EntityType, int, int, list[float]]]:
    """Address pieces (street, number, postcode, city, province) glued into whole addresses."""
    relevant = sorted(
        (
            p
            for p in pieces
            if labels.types.get(p.name) == EntityType.INDIRIZZO or p.name in labels.context
        ),
        key=lambda p: (p.start, p.end),
    )
    groups: list[list[_Piece]] = []
    for piece in relevant:
        if groups:
            last = groups[-1][-1]
            gap = text[last.end : piece.start] if piece.start >= last.end else ""
            if piece.start < last.end or _ADDRESS_GAP.fullmatch(gap):
                groups[-1].append(piece)
                continue
        groups.append([piece])
    result: list[tuple[EntityType, int, int, list[float]]] = []
    for group in groups:
        core = [p for p in group if p.name not in labels.context]
        if not core:
            continue  # a city, postcode or province alone stays readable (D7)
        if not any(_LETTERS.search(text, p.start, p.end) for p in core):
            continue  # a house number alone ("1990", "331/A") is not an address
        start = min(p.start for p in group)
        end = max(p.end for p in group)
        if end < len(text) and text[end] == ")" and "(" in text[start:end]:
            end += 1
        result.append((EntityType.INDIRIZZO, start, end, [s for p in core for s in p.scores]))
    return result


# Abbreviations whose period belongs to the span; other words lose a closing period.
_KEEP_PERIOD = frozenset({"inc", "corp", "coop", "agr", "soc", "fraz", "loc", "cons", "dott"})


def _drop_closing_period(text: str, start: int, end: int) -> int:
    """The period that closes a sentence is not part of the span ("Crippa & Vergani."), unlike
    the one of an abbreviation ("S.p.A.", "Inc.", "Rossi M.")."""
    while end - 2 > start and text[end - 2 : end] == "..":
        end -= 1  # "A.C." closing a sentence: one period belongs to the initials
    while end - 1 > start and text[end - 1] == ".":
        words = text[start : end - 1].split()
        token = words[-1].casefold() if words else ""
        abbreviation = "." in token or len(token) <= 3 or token in _KEEP_PERIOD
        if abbreviation and token not in _DOTLESS_FORMS:
            break
        end -= 1
    return end


def _cut_title(text: str, start: int, end: int) -> int:
    match = _TITLES.match(text, start, end)
    return match.end() if match is not None and match.end() < end else start


def to_spans(
    text: str,
    tokens: Sequence[TokenPrediction],
    labels: LabelMap,
    thresholds: Mapping[EntityType, float] = DEFAULT_THRESHOLDS,
) -> list[Span]:
    pieces = _clean(text, _aggregate(tokens, labels))
    candidates: list[tuple[EntityType, int, int, list[float]]] = [
        (labels.types[p.name], p.start, p.end, p.scores)
        for p in pieces
        if p.name in labels.types and labels.types[p.name] != EntityType.INDIRIZZO
    ]
    candidates = _join_same_type(text, candidates)
    candidates += _addresses(text, pieces, labels)
    institutions = [(m.start(), m.end()) for m in _INSTITUTION_PHRASE.finditer(text)]
    spans: list[Span] = []
    for type_, start, end, scores in candidates:
        score = sum(scores) / len(scores)
        if score < thresholds.get(type_, 1.0):
            continue
        if type_ == EntityType.PERSONA:
            start = _cut_title(text, start, end)
        start, end = _trim(text, start, end)
        end = _drop_closing_period(text, start, end)
        value = text[start:end].replace("-\n", "")
        letters = [c for c in value if c.isalpha()]
        if type_ == EntityType.SOCIETA and _SURNAME_INITIALS.fullmatch(value):
            type_ = EntityType.PERSONA  # "Vezzoli F.", "Moroni A.C.": a person, not a company
        if type_ == EntityType.PERSONA and _FOREIGN_REGISTRY.fullmatch(value):
            continue  # a chamber of commerce or a register, not a person
        if (
            type_ == EntityType.PERSONA
            and len(value.split()) >= 2
            and any(_is_trade_word(w) for w in value.split())
        ):
            type_ = EntityType.SOCIETA  # "Edil Rossi", "Rossi Vini": a business named by its trade
        if type_ == EntityType.PERSONA and value.casefold() in _PARTICLE_ONLY:
            continue
        if type_ == EntityType.SOCIETA and len(letters) <= 3 and not value.isupper():
            continue  # "Un.", "ps": noise, not a company name or acronym
        if type_ == EntityType.SOCIETA and (
            _INSTITUTION.match(value)
            or _NOT_COMPANY.fullmatch(text, start, end)
            or any(a <= start and end <= b for a, b in institutions)
        ):
            continue
        if start < end and any(c.isalnum() for c in text[start:end]):
            spans.append(Span(type_, start, end, round(score, 4), "model"))
    spans.sort(key=lambda s: (s.start, s.end))
    return spans

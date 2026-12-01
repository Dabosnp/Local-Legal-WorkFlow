"""Analysis pipeline (TRD 2.2, plan 006 step 10): rules + model + known entities.

1. deterministic rules; 2. NER model; 3. literal occurrences of the known entities (rule spans,
score 1.0); 4. overlap resolution (D6: rule spans stay whole); 5. propagation: every person,
company or address value found (at least 4 characters) masks all its other occurrences;
6. pseudonymization with the keys of D8 and the known pseudonyms.

Every failure becomes ``AnalysisError()`` without message or cause. No logging, no printing.
"""

from __future__ import annotations

import bisect
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from llw_anonymizer import rules
from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.models import MappingEntry
from llw_anonymizer.names import is_reduced_person, person_tokens
from llw_anonymizer.ner import NerBackend
from llw_anonymizer.ner.postprocess import is_trade_word
from llw_anonymizer.pseudonymize import Known, pseudonymize
from llw_anonymizer.rules import overlap

PROPAGATED_TYPES = (EntityType.PERSONA, EntityType.SOCIETA, EntityType.INDIRIZZO)
MIN_PROPAGATED_CHARS = 4
# Informal text: at most this share of the words of 3+ letters is capitalized (at least this many
# words), and names of 3+ letters are propagated in any case.
INFORMAL_MAX_CAPITALS = 0.2
INFORMAL_MIN_WORDS = 30
INFORMAL_MIN_NAME = 3

# An initial ("G. ") or a capitalized particle ("Di ", "Dall'") right before a person.
_BEFORE_PERSON = re.compile(
    r"(?:(?<![\w.])[A-ZÀ-Ý]\.[ ]|(?<![\w'’])(?:De|Di|Del|Della|Dello|Dal|Dalla|Lo|La|Van|Von)[ ]"
    r"|(?<![\w'’])(?:Dell|Dall|D|L)['’])$"
)
# An initial right after a person ("Rossi M.").
_AFTER_PERSON = re.compile(r"(?:[ ]|\n)[A-ZÀ-Ý]\.(?:-?[A-ZÀ-Ý]\.)*(?!\w)")
# A further hyphenated initial after an initial ("Lemaire J.-B.").
_MORE_INITIALS = re.compile(r"(?:-[A-ZÀ-Ý]\.)+(?!\w)")
# A word split by a hyphen at a line break ("Pasqui-\nelli"): the span takes both parts.
_HYPHEN_AFTER = re.compile(r"-\n[a-zà-ÿ]+")
_HYPHEN_BEFORE = re.compile(r"[A-Za-zÀ-ÿ]+-\n$")
# "Associati" closes the name of a professional firm, even split at a line break ("As-\nsociati").
_FIRM_TAIL = re.compile(r"[ ](?:Associat[ie]|As-\nsociat[ie])(?![\w'’])")
# A surname followed by one initial ("Furlanetto D."), or an initial followed by a particle and a
# surname ("C. Lo Bue"): the written forms of a person that no title announces.
_INITIALED = re.compile(
    r"(?<![\w.'’-])(?:([A-ZÀ-Ý][a-zà-ÿ'’]{3,})(?:[ ]|\n)[A-Z]\.(?![\w.]|[ ][A-ZÀ-Ý][a-zà-ÿ])"
    r"|[A-Z]\.[ ](?:De|Di|Del|Della|Dello|Dal|Dalla|Lo|La|Van|Von)[ ][A-ZÀ-Ý][a-zà-ÿ'’]{2,})"
)
_NOT_SURNAMES = frozenset(
    {"articolo", "sezione", "pagina", "comma", "capo", "titolo", "punto", "lettera", "allegato",
     "tabella", "figura", "parte", "libro", "paragrafo", "foglio", "mappale", "particella",
     "subalterno", "piano", "scala", "interno", "palazzina", "corpo", "lotto", "cassazione",
     "tribunale", "ordinanza", "sentenza", "decreto", "udienza", "ricorso", "totale"}
)  # fmt: skip
# The holder of an account written in brackets right after its IBAN: "IT60 X ... (Alfa Beta)".
_IBAN_HOLDER = re.compile(
    r"[ ]\((?:(?:Konto|Conto|Account|Compte|Cuenta|Beneficiario|Beneficiary)[ ])?"
    r"(?!(?:BIC|SWIFT|ABI|CAB|CIN|SEPA)(?![\w]))"
    r"([A-ZÀ-Ý][A-Za-zÀ-ÿ&'’.-]*(?:[ ][A-ZÀ-Ý&][A-Za-zÀ-ÿ&'’.-]*){0,3})\)"
)
_COMPANY_WORDS = re.compile(
    r"(?i:s\.?\s?r\.?\s?l|s\.?\s?p\.?\s?a|s\.?\s?n\.?\s?c|s\.?\s?a\.?\s?s|\bsoc\b|coop|studio"
    r"|ditta|banca|banco|cassa|istituto|&\s?c\b|group|holding|consorzio|associa|fondazione)"
)
_BLANK_GAP = re.compile(r"[ \t]{0,2}")
# A company named after its owner: "... di Lo Bue" (the owner's first name may follow).
_OWNED_BY = re.compile(r"[ ]di[ ][A-ZÀ-Ý][\w'’.-]*(?:[ ][A-ZÀ-Ý][\w'’.-]*){0,2}[ ]?$")
_WORD = re.compile(r"[^\W\d_]+")
_LONG_WORD = re.compile(r"[^\W\d_]{3,}")
_EMAIL_LOCAL = re.compile(r"(?<![\w.%+-])([A-Za-z][\w.+-]{2,40})@")
# In informal text a lower-case word after a greeting or an address cue is a name.
_INFORMAL_CUE = re.compile(
    r"(?<![\w'’])(?:ciao|salve|ps|p\.s\.|chiedi\s+a|chiedete\s+a|dillo\s+a|saluta|salutami)"
    r"[ ,]+([a-zà-ÿ]{3,})(?![\w'’])"
)
# ... and so is the lower-case word after "di" following a trade or a kinship noun.
# A trade noun directly followed by "di" is the name of the business itself, not of its owner.
_INFORMAL_OWNER = re.compile(
    r"(?<![\w'’])(?:(?:ditta|impresa|azienda)[ ][^.\n]{1,40}?"
    r"|(?:fratello|sorella|moglie|marito|figlio|figlia|cognato|cognata|socio|socia|cugino"
    r"|cugina|amico|amica|collega|zio|zia)(?:[ ][^.\n]{0,40}?)?)"
    r"[ ]di[ ]([a-zà-ÿ]{3,})(?![\w'’])"
)
_INFORMAL_NOT_NAMES = frozenset(
    {"tutti", "tutte", "ragazzi", "ragazze", "mille", "molte", "a", "ora", "dopo", "poi", "come",
     "allora", "che", "non", "per", "con", "senza", "anche", "lui", "lei", "loro", "voi", "noi",
     "ancora", "subito", "bene", "male", "domani", "oggi", "ieri", "prima", "mai", "qui", "qua"}
)  # fmt: skip
_TWO_NAMES = re.compile(r"[A-ZÀ-Ý][a-zà-ÿ'’]{2,}[ ][A-ZÀ-Ý][a-zà-ÿ'’]{2,}")


class AnalysisError(Exception):
    """The analysis failed: the caller answers with an explicit error (fail-closed, INV-1)."""


@dataclass(frozen=True, repr=False)
class AnalysisResult:
    spans: tuple[Span, ...]
    pseudonymized_text: str = field(repr=False)
    mapping: tuple[MappingEntry, ...] = field(repr=False)
    model_ms: float = 0.0
    # Pseudonym of each span, same order as ``spans`` (used by eval-anon's stability check).
    pseudonyms: tuple[str, ...] = field(default=(), repr=False)

    def __repr__(self) -> str:
        return f"AnalysisResult(spans={len(self.spans)}, mapping={len(self.mapping)})"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return format(repr(self), spec)


def _literal(value: str) -> re.Pattern[str] | None:
    words = value.split()
    if not words:
        return None
    body = r"\s+".join(re.escape(w) for w in words)
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE)


def _capitalized(word: str) -> bool:
    return word[:1].isupper() and (word[1:].islower() or word.isupper() or not word[1:].isalpha())


def _known_spans(text: str, known: Sequence[Known]) -> list[Span]:
    spans: list[Span] = []
    for entity in known:
        pattern = _literal(entity.value)
        if pattern is None:
            continue
        for match in pattern.finditer(text):
            spans.append(Span(entity.type, match.start(), match.end(), 1.0, "rule"))
    return spans


def _propagate(text: str, spans: list[Span]) -> list[Span]:
    """Other occurrences of the values found, not yet covered, as spans of the same type."""
    covered = bytearray(len(text))
    for span in spans:
        covered[span.start : span.end] = b"\x01" * (span.end - span.start)
    extra: list[Span] = []
    values: dict[tuple[EntityType, str], Span] = {}
    for span in spans:
        if span.type not in PROPAGATED_TYPES:
            continue
        value = text[span.start : span.end].strip()
        if len(value) < MIN_PROPAGATED_CHARS:
            continue
        values.setdefault((span.type, " ".join(value.casefold().split())), span)
    for (_, value), origin in values.items():
        pattern = _literal(value)
        if pattern is None:
            continue
        for match in pattern.finditer(text):
            if all(covered[match.start() : match.end()]):
                continue
            if " " not in value and not _capitalized(match.group()):
                continue  # a single word only as a name ("Ferro", not "in ferro", R8)
            extra.append(Span(origin.type, match.start(), match.end(), origin.score, origin.source))
    return extra


def _checked(text: str, spans: Sequence[Span]) -> list[Span]:
    result: list[Span] = []
    for span in spans:
        if not (isinstance(span, Span) and 0 <= span.start < span.end <= len(text)):
            raise AnalysisError()
        result.append(Span(span.type, span.start, span.end, span.score, "model"))
    return result


def _retype_reduced_people(text: str, spans: list[Span], known: Sequence[Known]) -> list[Span]:
    """A model "company" that is only a surname (with an initial) of a person of the text is a
    person: "la Coppola", "Bianchi D." (the model often types a lone surname as ORG)."""
    surnames: set[str] = set()
    for span in spans:
        if span.type is EntityType.PERSONA and not is_reduced_person(text[span.start : span.end]):
            surnames.update(person_tokens(text[span.start : span.end]))
    for entity in known:
        if entity.type is EntityType.PERSONA:
            surnames.update(person_tokens(entity.value))
    # A two-word "company" that starts or ends with the surname of a person written with an
    # initial elsewhere ("Pedrali F." and "Pedrali Faustino") is the same person.
    hints = {
        w
        for span in spans
        if span.type is EntityType.PERSONA
        for w in person_tokens(text[span.start : span.end])
        if len(w) >= 4
    }
    spans = [
        Span(EntityType.PERSONA, s.start, s.end, s.score, s.source)
        if s.source == "model"
        and s.type is EntityType.SOCIETA
        and _TWO_NAMES.fullmatch(text[s.start : s.end])
        and not _COMPANY_WORDS.search(text[s.start : s.end])
        and not any(is_trade_word(w) for w in text[s.start : s.end].split())
        and any(w in hints for w in person_tokens(text[s.start : s.end]))
        else s
        for s in spans
    ]
    result: list[Span] = []
    for span in spans:
        value = text[span.start : span.end]
        if span.source == "model" and span.type is EntityType.INDIRIZZO and "," not in value:
            # A model "address" without a number that only repeats the name of a person of the
            # text ("in De Simoni") is that person.
            words = [w for w in person_tokens(value) if len(w) >= 4]
            if words and all(w in hints for w in words) and not any(c.isdigit() for c in value):
                span = Span(EntityType.PERSONA, span.start, span.end, span.score, span.source)
        if (
            span.source == "model"
            and span.type is EntityType.SOCIETA
            and is_reduced_person(value)
            and not _COMPANY_WORDS.search(value)
        ):
            words = [w for w in person_tokens(value) if len(w) > 1]
            if words and all(w in surnames for w in words):
                span = Span(EntityType.PERSONA, span.start, span.end, span.score, span.source)
        result.append(span)
    return result


def _is_informal(text: str) -> bool:
    """Chat messages and quick e-mails are written almost without capitals: names are lower case."""
    words = _LONG_WORD.findall(text)
    if len(words) < INFORMAL_MIN_WORDS:
        return False
    capitals = sum(1 for w in words if w[0].isupper())
    return capitals / len(words) <= INFORMAL_MAX_CAPITALS


def _name_parts(text: str, spans: list[Span], known: Sequence[Known]) -> list[Span]:
    """Each name of a person found in full (at least 4 letters, capitalized or upper case in
    the text) marks its other occurrences: "il Rossi", "Rossi M." (D8, extended in step 14).
    In an informal text (almost no capitals) the lower-case occurrences are marked too, with
    names of at least 3 letters, and the parts of "name.surname@" addresses are names."""
    informal = _is_informal(text)
    origin: dict[str, Span] = {}
    for span in spans:
        value = text[span.start : span.end]
        if span.type is EntityType.PERSONA and not is_reduced_person(value):
            for word in _WORD.findall(value):
                origin.setdefault(word.casefold(), span)
    for entity in known:
        if entity.type is EntityType.PERSONA and not is_reduced_person(entity.value):
            for word in _WORD.findall(entity.value):
                origin.setdefault(word.casefold(), Span(EntityType.PERSONA, 0, 1, 1.0, "rule"))
    if informal:
        for cue in _INFORMAL_CUE.finditer(text):
            word = cue.group(1)
            if word.casefold() not in _INFORMAL_NOT_NAMES:
                origin.setdefault(word.casefold(), Span(EntityType.PERSONA, 0, 1, 0.8, "model"))
        for owner in _INFORMAL_OWNER.finditer(text):
            word = owner.group(1)
            if word.casefold() not in _INFORMAL_NOT_NAMES:
                origin.setdefault(word.casefold(), Span(EntityType.PERSONA, 0, 1, 0.8, "model"))
        for local in _EMAIL_LOCAL.findall(text):
            parts = re.split(r"[._-]", local)
            if len(parts) >= 2:
                for part in parts:
                    if part.isalpha():
                        origin.setdefault(
                            part.casefold(), Span(EntityType.PERSONA, 0, 1, 0.8, "model")
                        )
    # A name inside a longer company or address of the text stays part of it ("Edil Basile").
    held = sorted(
        (s.start, s.end)
        for s in spans
        if s.type in (EntityType.SOCIETA, EntityType.INDIRIZZO) and " " in text[s.start : s.end]
    )
    held_starts = [a for a, _ in held]
    extra: list[Span] = []
    for word in sorted(origin):
        if (
            len(word) < (INFORMAL_MIN_NAME if informal else MIN_PROPAGATED_CHARS)
            or not word.isalpha()
        ):
            continue
        source = origin[word]
        for match in re.finditer(rf"(?<![\w'’]){re.escape(word)}(?![\w'’])", text, re.IGNORECASE):
            if not informal and not _capitalized(match.group()):
                continue
            k = bisect.bisect_right(held_starts, match.start()) - 1
            if k >= 0 and match.end() <= held[k][1]:
                continue
            extra.append(
                Span(EntityType.PERSONA, match.start(), match.end(), source.score, source.source)
            )
    return extra


def _extend_people(text: str, spans: list[Span]) -> list[Span]:
    """Initials and particles next to a person are part of it ("G. Dall'Ongaro", "Rossi M.",
    "Di Bartolo")."""
    result: list[Span] = []
    for span in spans:
        if span.type is EntityType.PERSONA:
            start, end = span.start, span.end
            while True:
                before = _BEFORE_PERSON.search(text, max(0, start - 8), start)
                if before is None:
                    break
                start = before.start()
            after = _AFTER_PERSON.match(text, end)
            if after is not None:
                end = after.end()
            more = _MORE_INITIALS.match(text, end) if text[end - 1 : end] == "." else None
            if more is not None:
                end = more.end()
            span = Span(span.type, start, end, span.score, span.source)
        result.append(span)
    return result


def _initialed_people(text: str, spans: list[Span]) -> list[Span]:
    """ "Furlanetto D." and "C. Lo Bue": a name with one initial is a person even when the model
    saw nothing (the model misses names in tables and signature lines)."""
    extra: list[Span] = []
    taken = sorted((s.start, s.end) for s in spans)
    starts = [a for a, _ in taken]
    for match in _INITIALED.finditer(text):
        if match.group(1) is not None and match.group(1).casefold() in _NOT_SURNAMES:
            continue
        k = bisect.bisect_left(starts, match.end()) - 1
        if k >= 0 and taken[k][1] > match.start():
            continue  # a detector already covers (part of) it
        if k >= 1 and taken[k - 1][1] > match.start():
            continue
        extra.append(Span(EntityType.PERSONA, match.start(), match.end(), 0.7, "model"))
    return extra


def _iban_holders(text: str, spans: list[Span]) -> list[Span]:
    """A name in brackets right after an IBAN is the holder of the account (a company when no
    detector typed it otherwise)."""
    extra: list[Span] = []
    taken = sorted((s.start, s.end) for s in spans if s.type is not EntityType.IBAN)
    for iban in spans:
        if iban.type is not EntityType.IBAN:
            continue
        holder = _IBAN_HOLDER.match(text, iban.end)
        if holder is None:
            continue
        start, end = holder.start(1), holder.end(1)
        k = bisect.bisect_left(taken, (end, 0))
        if not any(a < end and start < b for a, b in taken[max(0, k - 8) : k]):
            extra.append(Span(EntityType.SOCIETA, start, end, 0.8, "model"))
    return extra


def _complete_hyphenation(text: str, spans: list[Span]) -> list[Span]:
    """A name split by a hyphen at a line break is one entity (LABELING.md): both parts are
    covered, whichever part the detectors found."""
    result: list[Span] = []
    for span in spans:
        if span.type in PROPAGATED_TYPES:
            start, end = span.start, span.end
            tail = _FIRM_TAIL.match(text, end) if span.type is EntityType.SOCIETA else None
            if tail is not None:
                end = tail.end()
            after = _HYPHEN_AFTER.match(text, end)
            if after is not None:
                end = after.end()
            before = _HYPHEN_BEFORE.search(text, max(0, start - 40), start)
            if before is not None and start < len(text) and text[start].islower():
                start = before.start()
            span = Span(span.type, start, end, span.score, span.source)
        result.append(span)
    return result


def _merge_company_pieces(text: str, spans: list[Span]) -> list[Span]:
    """Pieces of one company name that the model typed differently are one company:
    "Gioielleria | Ferro | & Figli" (company, person, company) and the owner after "di"
    ("Lucana Ferramenta di Lo Bue" + "Settimo"). The first piece may come from a rule; the
    pieces that join it are model spans, with only blanks between them."""
    result: list[Span] = []
    ordered = sorted(spans, key=lambda s: (s.start, s.end))
    i = 0
    while i < len(ordered):
        span = ordered[i]
        if span.type is EntityType.SOCIETA:
            j = i
            while j + 1 < len(ordered):
                nxt = ordered[j + 1]
                gap = text[ordered[j].end : nxt.start]
                if nxt.source != "model" or not _BLANK_GAP.fullmatch(gap):
                    break
                after = ordered[j + 2] if j + 2 < len(ordered) else None
                if nxt.type is EntityType.SOCIETA:
                    j += 1
                elif (
                    nxt.type in (EntityType.PERSONA, EntityType.INDIRIZZO)
                    and after is not None
                    and after.type is EntityType.SOCIETA
                    and after.source == "model"
                    and _BLANK_GAP.fullmatch(text[nxt.end : after.start])
                    and nxt.end - nxt.start <= 24
                ):
                    j += 2
                elif nxt.type is EntityType.PERSONA and _OWNED_BY.search(
                    text[span.start : ordered[j].end]
                ):
                    j += 1
                    break
                else:
                    break
            if j > i:
                span = Span(span.type, span.start, ordered[j].end, span.score, span.source)
            i = j
        result.append(span)
        i += 1
    return result


def _join_adjacent(text: str, spans: list[Span]) -> list[Span]:
    """Neighbouring spans of the same model type separated only by blanks are one entity
    (a rule "Alessia" and a model "Gentile" are "Alessia Gentile")."""
    joined: list[Span] = []
    for span in sorted(spans, key=lambda s: (s.start, s.end)):
        if joined:
            last = joined[-1]
            gap = text[last.end : span.start]
            if (
                last.type is span.type
                and span.type in PROPAGATED_TYPES
                and _BLANK_GAP.fullmatch(gap)
            ):
                main = last if last.end - last.start >= span.end - span.start else span
                joined[-1] = Span(
                    span.type, last.start, span.end, max(last.score, span.score), main.source
                )
                continue
        joined.append(span)
    return joined


def analyze(text: str, known: Sequence[Known], backend: NerBackend) -> AnalysisResult:
    try:
        rule_spans = rules.detect(text)
        started = time.perf_counter()
        model_spans = _checked(text, backend.predict(text))
        model_ms = (time.perf_counter() - started) * 1000
        spans = overlap.resolve([*rule_spans, *model_spans, *_known_spans(text, known)], text)
        spans = _retype_reduced_people(text, spans, known)
        spans = overlap.resolve([*spans, *_name_parts(text, spans, known)], text)
        spans = overlap.resolve(_extend_people(text, spans), text)
        spans = overlap.resolve([*spans, *_iban_holders(text, spans)], text)
        spans = overlap.resolve([*spans, *_initialed_people(text, spans)], text)
        spans = overlap.resolve(_complete_hyphenation(text, spans), text)
        spans = _merge_company_pieces(text, spans)
        spans = _join_adjacent(text, spans)
        spans = overlap.resolve([*spans, *_propagate(text, spans)], text)
        spans = _join_adjacent(text, spans)
        result = pseudonymize(text, spans, known)
        return AnalysisResult(
            spans=result.spans,
            pseudonymized_text=result.text,
            mapping=result.mapping,
            model_ms=round(model_ms, 2),
            pseudonyms=result.pseudonyms,
        )
    except Exception:
        raise AnalysisError() from None

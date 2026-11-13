"""Canonical keys of persons, companies and addresses (plan 006, D8).

Two spellings of the same person, company or address give the same key, so they share one
pseudonym: "Mario Rossi", "ROSSI MARIO", "Avv. Mario Rossi" and "Rossi Mario"; "Alfa S.r.l." and
"ALFA SRL"; "V.le Europa 3" and "Viale Europa 3". Reduced forms ("M. Rossi", "Rossi") are linked
to a full name only when the match is unique (``link_reduced``). No logging, no printing.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_TITLES = re.compile(
    r"\b(?:avvocat[oa]|avv|dott\.?ssa|dottoressa|dottor|dott|dr|sig\.?ra|sig\.?na|signora|signor"
    r"|sig|prof\.?ssa|prof|ing|geom|rag|arch|notaio|giudice|cons|isp|brig|mar|egr"
    r"|gent\.?m[oa])\b\.?",
    re.IGNORECASE,
)
_LEGAL_FORMS = (
    (re.compile(r"\bs\.?\s?r\.?\s?l\.?\s?s\b\.?", re.IGNORECASE), " srls "),
    (re.compile(r"\bs\.?\s?r\.?\s?l\b\.?", re.IGNORECASE), " srl "),
    (re.compile(r"\bs\.?\s?p\.?\s?a\b\.?", re.IGNORECASE), " spa "),
    (re.compile(r"\bs\.?\s?a\.?\s?s\b\.?", re.IGNORECASE), " sas "),
    (re.compile(r"\bs\.?\s?n\.?\s?c\b\.?", re.IGNORECASE), " snc "),
    (re.compile(r"\bs\.?\s?c\.?\s?a\.?\s?r\.?\s?l\b\.?", re.IGNORECASE), " scarl "),
    (re.compile(r"\bsoc\.?\s?coop\b\.?", re.IGNORECASE), " coop "),
    (re.compile(r"\bsociet[aà]\s+cooperativa\b", re.IGNORECASE), " coop "),
    (re.compile(r"&\s?c\b\.?", re.IGNORECASE), " ec "),
)
_ADDRESS_ABBREVIATIONS = (
    (re.compile(r"\bv\.\s?le\b\.?", re.IGNORECASE), "viale"),
    (re.compile(r"\bp\.\s?zz?a\b\.?", re.IGNORECASE), "piazza"),
    (re.compile(r"\bp\.\s?le\b\.?", re.IGNORECASE), "piazzale"),
    (re.compile(r"\bc\.\s?so\b\.?", re.IGNORECASE), "corso"),
    (re.compile(r"\bl\.\s?go\b\.?", re.IGNORECASE), "largo"),
    (re.compile(r"\bstr\b\.", re.IGNORECASE), "strada"),
    (re.compile(r"\bloc\b\.", re.IGNORECASE), "localita"),
    (re.compile(r"\bfraz\b\.", re.IGNORECASE), "frazione"),
    (re.compile(r"\bc\.\s?da\b\.?", re.IGNORECASE), "contrada"),
    (re.compile(r"\b(?:n|nr|civ)\b\.?\s?(?=[0-9])|\bn°\s?", re.IGNORECASE), ""),
)
_PARTICLES = frozenset(
    {"De", "Di", "Del", "Della", "Dello", "Dal", "Dalla", "Lo", "La", "Van", "Von", "DE", "DI"}
)
_INITIAL = re.compile(r"^[^\W\d_]\.?$")


def _plain(value: str) -> str:
    """NFC, final apostrophe as an accent ("Nicolo'" = "Nicolò"), accents removed, casefold."""
    text = unicodedata.normalize("NFC", value)
    text = re.sub(r"([aeiouAEIOU])['’](?=\s|$|[,.;:])", r"\1", text)
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.casefold()


def _words(value: str) -> list[str]:
    return re.sub(r"[^\w]+", " ", value).split()


def person_tokens(value: str) -> list[str]:
    """Words of a person name without titles, accents and punctuation (order kept)."""
    return _words(_plain(_TITLES.sub(" ", value)))


def person_key(value: str) -> str:
    return " ".join(sorted(person_tokens(value)))


def company_key(value: str) -> str:
    text = _plain(value)
    for pattern, replacement in _LEGAL_FORMS:
        text = pattern.sub(replacement, text)
    return " ".join(_words(text))


def company_name(value: str) -> str:
    """The company key without the legal form (to link "Alfa" to "Alfa S.r.l.")."""
    forms = {"srls", "srl", "spa", "sas", "snc", "scarl", "coop", "ss", "ec"}
    return " ".join(w for w in company_key(value).split() if w not in forms)


def address_key(value: str) -> str:
    text = _plain(value)
    for pattern, replacement in _ADDRESS_ABBREVIATIONS:
        text = pattern.sub(replacement + " " if replacement else "", text)
    return " ".join(_words(text))


def is_reduced_person(value: str) -> bool:
    """A surname alone or with an initial ("Rossi", "M. Rossi", "Rossi M.")."""
    tokens = [t for t in re.split(r"\s+", _TITLES.sub(" ", value).strip()) if t]
    # A capitalized particle is part of the surname: "Di Bartolo" is a surname alone.
    tokens = [t for t in tokens if t not in _PARTICLES] or tokens
    if len(tokens) == 1:
        return True
    return any(_INITIAL.match(t) for t in tokens)


def link_reduced(value: str, full_names: Iterable[str]) -> str | None:
    """The only full name compatible with a reduced form, or ``None`` (ambiguous or none).

    Compatible: the reduced form's surname is one of the full name's words and, if an initial is
    present, another word of the full name starts with it.
    """
    raw = [t for t in re.split(r"\s+", _TITLES.sub(" ", value).strip()) if t]
    initials = [_plain(t)[0] for t in raw if _INITIAL.match(t)]
    words = [w for t in raw if not _INITIAL.match(t) for w in _words(_plain(t))]
    if not words:
        return None
    candidates: set[str] = set()
    for full in full_names:
        tokens = person_tokens(full)
        if is_reduced_person(full) or len(tokens) < 2:
            continue
        if not all(w in tokens for w in words):
            continue
        rest = list(tokens)
        for w in words:
            rest.remove(w)
        if initials and not any(r.startswith(initials[0]) for r in rest):
            continue
        candidates.add(person_key(full))
    if len(candidates) != 1:
        return None
    return next(iter(candidates))

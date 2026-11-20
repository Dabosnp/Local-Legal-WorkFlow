"""Support rule for persons (plan 006, D17): a title followed by a name.

"Avv. Mario Rossi", "Dott.ssa ANNA DE LUCA", "Sig. M. Rossi": the title stays out of the span
(D7). It is a safety net for the model, not a full person recognizer.
"""

import re

from llw_anonymizer.entities import EntityType, Span

_TITLE = (
    r"(?i:avv|avvocat[oa]|dott\.ssa|dott|dottor|dottoressa|dr|sig\.ra|sig\.na|sig|signor|signora"
    r"|prof\.ssa|prof|ing|geom|rag|arch|notaio|giudice|cons|isp|brig|mar|egr|gent\.m[oa])"
)
# Capitalized only: lowercase "di", "del" are prepositions ("del Foro di Parma").
_PARTICLE = r"(?:De|Di|Del|Della|Dello|Dal|Dalla|Lo|La|Van|Von)"
_WORD = (
    r"(?:(?:[Dd]ell|[Dd]all|[Dd]|[Ll])['’])?"
    r"(?:[A-ZÀ-Ý][a-zà-ÿ'’]+|[A-ZÀ-Ý]{2,}|[A-ZÀ-Ý]['’][A-ZÀ-Ýa-zà-ÿ]+|[A-Z]\.)"
)
_NAME_WORD = rf"(?:{_PARTICLE}[ ])?{_WORD}"
_PATTERN = re.compile(
    rf"(?<![A-Za-zÀ-ÿ]){_TITLE}\.?(?:[ ]{_TITLE}\.?)?[ ]+"
    rf"(?P<name>{_NAME_WORD}(?:[ ]{_NAME_WORD}){{0,3}})"
)
_NAME_WORD_RE = re.compile(_NAME_WORD)
# Capitalized words that are not names: they end the name (or reject it if first).
_STOP = frozenset(
    {
        "il", "lo", "la", "le", "i", "gli", "un", "una", "in", "per", "con", "nel", "nella",
        "presidente", "giudice", "tribunale", "avvocato", "dottore", "signore", "signora",
        "studio", "societa", "società", "spett", "egregio", "gentile", "ufficio", "relatore",
        "istruttore", "consigliere", "procuratore", "difensore", "che", "e", "ed", "ai", "al",
        "stato", "pace", "st", "sez", "civ", "pen", "app", "cost", "giust", "amm", "reg", "sent",
    }
)  # fmt: skip

_PARTICLES_ONLY = frozenset(
    {"de", "di", "del", "della", "dello", "dal", "dalla", "lo", "la", "van", "von"}
)

SCORE = 0.8


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _PATTERN.finditer(text):
        start = match.start("name")
        end = start
        for word in _NAME_WORD_RE.finditer(match.group("name")):
            unit = word.group()
            if unit.split()[-1].strip(".").casefold() in _STOP:
                break
            end = start + word.end()
        # A bare particle is not a name ("GIUDICE DI PACE": "DI" before a stop word).
        if end > start and text[start:end].casefold() not in _PARTICLES_ONLY:
            spans.append(Span(EntityType.PERSONA, start, end, SCORE))
    return spans

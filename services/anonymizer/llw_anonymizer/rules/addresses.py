"""Support rule for addresses (plan 006, D17): toponym + name + civic number [+ CAP, city, (XX)].

"Via Garibaldi 12, 00100 Roma (RM)", "V.le dei Tigli 7/A", "Loc. Poggio Alto snc", "C.so
Italia n. 45, Bari". A city alone is never matched (D7): a civic number is always required.
"""

import re

from llw_anonymizer.entities import EntityType, Span

_TOPONYM = (
    r"(?i:via|viale|v\.le|piazza|p\.zza|p\.za|piazzale|p\.le|corso|c\.so|largo|l\.go|vicolo"
    r"|vico|strada|str\.|località|localita'?|loc\.|frazione|fraz\.|contrada|c\.da|borgo|b\.go"
    r"|lungomare|salita|traversa|calle|piazzetta|rione|podere|cascina)"
)
_PARTICLE = r"(?:d[aei]|del|dell['’]|della|delle|dello|dei|degli|al|alla|alle|ai|sul|sulla|di|in)"
_NAME_WORD = r"(?:[A-ZÀ-Ý0-9][A-Za-zÀ-ÿ0-9'’.-]*|" + _PARTICLE + ")"
_CIVIC = (
    r"(?:(?:(?i:n\.?|nr\.?|n°|civ\.?)\s?)?[0-9]{1,4}(?:\s?/\s?[0-9A-Za-z]{1,2}|[A-Za-z](?![A-Za-z]))?"
    r"|(?i:snc|s\.n\.c\.?|s\.n\.)|(?i:km)\s?[0-9]{1,4}(?:[,.][0-9]{1,3})?)"
)
# "scala B, interno 12, piano 3" right after the civic number (LABELING.md).
_INSIDE = r"(?:,?[ ](?i:scala|sc\.|interno|int\.|piano)[ ]?[0-9A-Za-z]{1,3}(?![0-9A-Za-z])){0,3}"
_CITY_WORD = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ'’-]+"
_TAIL = (
    rf"(?:,?[ ](?:[0-9]{{5}}[ ])?"
    rf"(?P<city>{_CITY_WORD}(?:[ ](?:{_PARTICLE}[ ])?{_CITY_WORD}){{0,2}})"
    r"(?:[ ]?\([A-Z]{2}\))?)?"
)
_PATTERN = re.compile(
    rf"(?<![A-Za-zÀ-ÿ]){_TOPONYM}[ ]+{_NAME_WORD}(?:[ ]{_NAME_WORD}){{0,5}},?[ ]{_CIVIC}"
    rf"(?![0-9A-Za-z]){_INSIDE}{_TAIL}"
)
# A capitalized word after the civic number that starts a new sentence is not a city.
_NOT_CITY = frozenset(
    {"il", "lo", "la", "le", "i", "gli", "in", "per", "con", "si", "che", "e", "cap", "tel", "c.f"}
)

SCORE = 0.9


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _PATTERN.finditer(text):
        end = match.end()
        city = match.group("city")
        if city is not None and city.split()[0].casefold() in _NOT_CITY:
            end = match.start("city")
            while end > match.start() and text[end - 1] in " ,":
                end -= 1
            # Drop a postcode left without its city.
            postcode = re.search(r"[ ,]+[0-9]{5}$", text[match.start() : end])
            if postcode is not None:
                end = match.start() + postcode.start()
        spans.append(Span(EntityType.INDIRIZZO, match.start(), end, SCORE))
    return spans

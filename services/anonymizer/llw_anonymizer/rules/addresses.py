"""Support rule for addresses (plan 006, D17): toponym + name + civic number [+ CAP, city, (XX)].

"Via Garibaldi 12, 00100 Roma (RM)", "V.le dei Tigli 7/A", "Loc. Poggio Alto snc", "C.so
Italia n. 45, Bari". A city alone is never matched (D7): a civic number (or "snc", "km", "lotto",
or a postcode) is always required.

Rural addresses are chains of components separated by commas ("Cascina Malpaga snc, fraz.
Mairano, 26839 Zelo Buon Persico (LO)", "Podere Le Ginestre, SS 417 km 34,200, 95041 Caltagirone");
foreign addresses follow the toponyms of the main European languages and end at the country.
"""

import re

from llw_anonymizer.entities import EntityType, Span

_TOPONYM = (
    r"(?i:via|viale|v\.le|piazza|p\.zza|p\.za|piazzale|p\.le|corso|c\.so|largo|l\.go|vicolo"
    r"|vico|vic\.|strada|str\.|località|localita'?|loc\.|frazione|fraz\.|contrada|c\.da|borgo|b\.go"
    r"|lungomare|salita|traversa|calle|piazzetta|rione|podere|cascina|masseria|maso|baglio"
    r"|zona[ ]+(?:industriale|artigianale|produttiva)|regione)"
)
_PARTICLE = r"(?:d[aei]|del|dell['’]|della|delle|dello|dei|degli|al|alla|alle|ai|sul|sulla|di|in)"
_NAME_WORD = (
    r"(?:[A-ZÀ-Ý][A-Za-zÀ-ÿ0-9'’.]*(?:-[A-Za-zÀ-ÿ0-9'’.]+)*(?:-\n[a-zà-ÿ]+)?|ca['’](?![A-Za-zÀ-ÿ])|(?:dell|dall|nell|sull|all)['’][A-ZÀ-Ý][A-Za-zÀ-ÿ'’-]*"
    r"|(?:d[aei]|del|della|delle|dello|dei|degli|al|alla|alle|ai|sul|sulla|di|in)(?![A-Za-zÀ-ÿ'’]))"
)
_NUMBER = (
    r"(?:(?:(?i:n\.?|nr\.?|n°|civ\.?)\s?)?[0-9]{1,4}(?:\s?/\s?[0-9A-Za-z]{1,2}|[A-Za-z](?![A-Za-z]))?"
    r"|(?i:snc|s\.n\.c\.?|s\.n\.)|(?i:km)\s?[0-9]{1,4}(?:[,.+][0-9]{1,3})?"
    r"|(?i:lotto)[ ][0-9]{1,3})"
)
# "scala B, interno 12, piano 3" right after the civic number (LABELING.md).
_INSIDE = r"(?:,?[ ](?i:scala|sc\.|interno|int\.|piano)[ ]?[0-9A-Za-z]{1,3}(?![0-9A-Za-z])){0,3}"
# State and provincial roads: "SS 115 km 46,400", "S.P. 6", "Strada Provinciale 394 km 12+300".
_ROAD = (
    r"(?:S\.?[PSRC]\.?|(?i:strada[ ]+(?:provinciale|statale|regionale|comunale)))[ ]"
    r"(?:n\.[ ]?)?[0-9]{1,4}(?:[ ](?i:km)[ ]?[0-9]{1,4}(?:[,.+][0-9]{1,3})?)?"
)
_COMPONENT = (
    rf"(?:{_ROAD}|(?i:zona[ ]+(?:industriale|artigianale|produttiva))[ ]{_NUMBER}(?![0-9A-Za-z])"
    rf"|{_TOPONYM}(?:[ ]|\n)(?:[0-9]{{1,2}}(?=[ ][A-ZÀ-Ý])[ ])?{_NAME_WORD}"
    rf"(?:[ ]{_NAME_WORD}){{0,5}}"
    rf"(?:,?[ ]{_NUMBER}(?![0-9A-Za-z]){_INSIDE})?)"
)
# "Loc. Stintino, Porto Mannu snc": a bare name closed by "snc" after a rural component.
_BARE = rf"{_NAME_WORD}(?:[ ]{_NAME_WORD}){{0,2}}[ ](?i:snc|s\.n\.)"
_CITY_WORD = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ'’-]+"
_COUNTRY = (
    r"(?:Svizzera|Suisse|Schweiz|Switzerland|Francia|France|Germania|Deutschland|Germany"
    r"|Belgio|Belgique|België|Belgium|Austria|Österreich|Spagna|España|Spain|Portogallo|Portugal"
    r"|Regno[ ]Unito|United[ ]Kingdom|U\.?K\.?|Stati[ ]Uniti|U\.?S\.?A\.?|Irlanda|Ireland"
    r"|Lussemburgo|Luxembourg|Olanda|Paesi[ ]Bassi|Netherlands|Nederland|Malta|Grecia|Croazia"
    r"|Slovenia|Romania|Polonia|Poland|Polen|Italia|Italy|Italien|Italie|Ungheria|Bulgaria|Turchia|Albania|Svezia|Sverige|Sweden"
    r"|Norvegia|Norway|Danimarca|Denmark|Finlandia|Finland|Canada|Cina|Giappone|Brasile|Argentina"
    r"|Australia|Liechtenstein|(?:Repubblica[ ]di[ ])?San[ ]Marino|Principato[ ]di[ ]Monaco"
    r"|Città[ ]del[ ]Vaticano|Emirati[ ]Arabi[ ]Uniti|Repubblica[ ]Ceca|Slovacchia)"
)
_TAIL = (
    rf"(?:,?[ ](?:[0-9]{{5}}[ ])?"
    rf"(?P<city>{_CITY_WORD}(?:[ ](?:(?:{_PARTICLE}|d['’])[ ]?)?{_CITY_WORD}){{0,2}})"
    r"(?:[ ]?\([A-Z]{2}\))?)?"
)
_CHAIN = rf"{_COMPONENT}(?:,[ ](?:{_COMPONENT}|{_BARE})){{0,3}}"
_PATTERN = re.compile(
    rf"(?<![A-Za-zÀ-ÿ]){_CHAIN}{_TAIL}(?:,[ ](?P<country>{_COUNTRY})(?![A-Za-zÀ-ÿ]))?"
)
# A civic number, "snc", a kilometre, a lot or a postcode is needed: a place name is not enough.
_EVIDENCE = re.compile(
    r"(?<![A-Za-z0-9])(?i:snc|s\.n\.c?\.?)(?![A-Za-z])|(?i:km)[ ]?[0-9]|(?i:lotto)[ ][0-9]"
    r"|(?<![0-9])[0-9]{5}(?![0-9])|[A-Za-zÀ-ÿ'’.][ ]+(?:(?i:n\.?|nr\.?|n°|civ\.?)[ ]?)?[0-9]{1,4}"
    r"(?:/[0-9A-Za-z]{1,2}|[A-Za-z])?(?![0-9A-Za-z])"
)

# Foreign addresses: street word + number, then pieces ("Suite 310", "1204 Genève", "Leeds
# LS12 1DR", "FL 33602") and the country.
# Hyphenated parts are explicit and each starts with the hyphen, so the word classes never overlap
# with the separators and are bounded (plan 006 review: cubic on "A-" * n). A trailing hyphen is
# a line break.
_F_NAME = r"[A-ZÀ-ÝĀ-Ž][A-Za-zÀ-ÿĀ-ž'’]{0,40}(?:-[A-Za-zÀ-ÿĀ-ž'’]{1,40}){0,4}-?"
_F_LEAD = r"(?:de|du|des|la|le|les|del|de la|der|van|von)"
_F_STREET = (
    r"(?:(?:[0-9]{1,4}[A-Za-z]?[ ])?(?i:rue|avenue|boulevard|bd\.?|chemin|allée|calle|avenida|rua"
    rf"|plaza|paseo)[ ]+(?:{_F_LEAD}[ ])?{_F_NAME}(?:[ ]{_F_NAME}){{0,2}}"
    r"(?:[ ,]+[0-9]{1,4}[A-Za-z]?(?![0-9A-Za-z]))?"
    rf"|{_F_NAME}(?:[ ]{_F_NAME}){{0,1}}"
    r"(?:straße|strasse|gasse|weg|platz|allee|laan|straat|gatan|gata|vägen)[ ]"
    r"[0-9]{1,4}[a-z]?"
    rf"|(?i:ul\.|ulica)[ ]+{_F_NAME}(?:[ ]{_F_NAME}){{0,2}}[ ][0-9]{{1,4}}(?:/[0-9]{{1,3}})?"
    rf"|{_F_NAME}-(?i:rue)[ ]+[0-9]{{1,4}}"
    rf"|[0-9]{{1,5}}[ ]{_F_NAME}(?:[ ]{_F_NAME}){{0,2}}[ ](?:Road|Street|Drive|Avenue|Lane|Way"
    r"|Boulevard|Blvd|Rd|St|Close|Court|Square))"
)
_F_CITY = rf"{_F_NAME}(?:[ ]{_F_NAME}){{0,2}}"
_F_PIECE = (
    r"(?:(?i:suite|unit|apt|flat|floor|bldg)[ ][0-9A-Za-z-]{1,5}"
    rf"|(?:[A-Z]{{1,2}}-)?[0-9]{{2,5}}(?:[ -][0-9]{{2,3}})?[ ]{_F_CITY}"
    rf"|{_F_CITY}[ ][A-Z]{{1,2}}[0-9][0-9A-Z]?[ ][0-9][A-Z]{{2}}"
    rf"|{_F_CITY},[ ][A-Z]{{2}}[ ][0-9]{{5}}"
    rf"|{_COUNTRY})"
)
_F_UNIT = r"(?:(?i:suite|unit|apt|flat|floor|bldg)[ ][0-9A-Za-z-]{1,5},[ ])?"
_FOREIGN = re.compile(
    rf"(?<![A-Za-zÀ-ÿ0-9]){_F_UNIT}{_F_STREET}(?:,[ ]{_F_PIECE}){{0,5}}(?![A-Za-zÀ-ÿ])"
)
# A capitalized word after the civic number that starts a new sentence is not a city.
_NOT_CITY = frozenset(
    {"il", "lo", "la", "le", "i", "gli", "in", "per", "con", "si", "che", "e", "cap", "tel", "c.f"}
)

COUNTRY_TAIL = re.compile(rf"(?:,[ ])(?:{_COUNTRY})(?![A-Za-zÀ-ÿ])")
SCORE = 0.9


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _PATTERN.finditer(text):
        end = match.end()
        city = match.group("city")
        if match.group("country") is None and (
            city is not None and city.split()[0].casefold() in _NOT_CITY
        ):
            end = match.start("city")
            while end > match.start() and text[end - 1] in " ,":
                end -= 1
            # Drop a postcode left without its city.
            postcode = re.search(r"[ ,]+[0-9]{5}$", text[match.start() : end])
            if postcode is not None:
                end = match.start() + postcode.start()
        if _EVIDENCE.search(text, match.start(), end) is None:
            continue
        spans.append(Span(EntityType.INDIRIZZO, match.start(), end, SCORE))
    for match in _FOREIGN.finditer(text):
        spans.append(Span(EntityType.INDIRIZZO, match.start(), match.end(), SCORE))
    return spans

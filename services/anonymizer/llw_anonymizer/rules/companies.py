"""Support rule for companies (plan 006, D17): 1-6 words followed by a legal form.

"Alfa Costruzioni S.r.l.", "ROSSI MARIO & C. S.N.C.", "Beta soc. coop.": the legal form stays
in the span (LABELING.md). Also "Ditta individuale ..." and "Studio Legale/Associato ...", the
private bodies without a legal form that LABELING.md counts as companies.
"""

import re

from llw_anonymizer.entities import EntityType, Span

# Words are bounded (40 characters after the first): a word class that contains ".'’-" would
# otherwise start a scan to the end of the text at every position of "A." * n (plan 006 review,
# quadratic).
# A capitalized word may be split by a hyphen at a line break ("Agri-\ncola").
_CAPITAL = r"[A-ZÀ-Ý0-9][A-Za-zÀ-ÿ0-9'’.-]{0,40}(?:-\n[a-zà-ÿ][A-Za-zÀ-ÿ0-9'’.-]{0,40})?"
# Connectors inside a name (Italian, French, German, Dutch, Portuguese).
_WORD = rf"(?:{_CAPITAL}|&|e|di|del|della|delle|dei|degli|d'|in|des|du|de|von|der|van|zu|dos|das)"
_FORM = (
    r"(?i:(?:&\s?C\.\s)?(?:s\.?\s?r\.?\s?l\.?(?:\s?s\.?)?|s\.?\s?p\.?\s?a\.?|s\.?\s?a\.?\s?s\.?"
    r"|s\.?\s?n\.?\s?c\.?|s\.\s?s\.|s\.?\s?c\.?\s?a\.?\s?r\.?\s?l\.?|soc\.?\s?coop\.?(?:\s?a\s?r\.?\s?l\.?)?"
    r"|s\.?\s?d\.?\s?f\.?|a[ ]r\.?\s?l\.?|societ[aà]\s+cooperativa|societ[aà]\s+semplice"
    r"|a[ ]responsabilit[àa][ ]limitata"
    r"|societ[aà]\s+agricola(?:[ ]s\.?\s?r\.?\s?l\.?|[ ]s\.?\s?s\.?)?)|&\s?C\.)"
)
# Foreign legal forms (case sensitive: "AG" and "Co" are ordinary words in other spellings).
_FOREIGN_FORM = (
    r"(?:GmbH(?:[ ]&[ ]Co\.?[ ]KG)?|AG|KG|OHG|Inc\.?|Ltd\.?|LLC|LLP|Lda|Ltda|S\.?A\.?R\.?L\.?"
    r"|SCEA|SARL|B\.V\.|BV|N\.V\.|Corp\.?|Pty|PLC|S\.L\.U?\.?|S\.A\.|A/S|ApS"
    r"|a\.s\.|d\.o\.o\.|s\.r\.o\.|Sp\.[ ]z[ ]o\.o\.|Oy|Kft\.|Zrt\.)"
)
# A company in liquidation keeps the status in the name ("... S.p.A. in liquidazione giudiziale").
_STATUS = (
    r"(?:[ ]in[ ](?:liquidazione(?:[ ](?:giudiziale|coatta[ ]amministrativa|volontaria))?"
    r"|l\.c\.a\.))?"
)
_WITH_FORM = re.compile(
    rf"(?<![A-Za-zÀ-ÿ0-9]){_CAPITAL}(?:[ ]{_WORD}){{0,5}}[ ,]+(?:{_FORM}|{_FOREIGN_FORM})"
    rf"(?![A-Za-zÀ-ÿ0-9]){_STATUS}"
)
_FIRM = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?:Ditta|(?i:ditta\s+individuale)|(?i:studio)[ ]+(?i:legale|associato|tecnico"
    r"|notarile|commerciale|professionale|peritale)(?:[ ]+(?i:associato))?)"
    rf"[ ]+{_CAPITAL}(?:[ ](?:&[ ])?{_CAPITAL}){{0,3}}"
)
# A generic "ditta" before a name is not part of it ("la ditta Edilponteggi di Vezzoli Fulvio").
# "impresa" is not used: it often precedes the name of a person (measured on the holdout v1).
_LOWER_FIRM = re.compile(
    rf"(?<=[ '’]ditta[ ]){_CAPITAL}(?:[ ]{_CAPITAL}){{0,3}}"
    rf"(?:[ ]di[ ]{_CAPITAL}[ ]{_CAPITAL})?"
)
# A shop or workshop named by its trade ("Gioielleria Ferro & Figli", "Segheria Valle Brembana"):
# Italian trade nouns end in "-eria" or "-ificio". Public offices that share the ending
# ("Cancelleria") are excluded by the public words below.
_TRADE = re.compile(
    r"(?<![A-Za-zÀ-ÿ])[A-ZÀ-Ý][a-zà-ÿ]*(?:eria|ificio)"
    rf"(?:[ ](?:(?:di|del|della|e|&)[ ])?{_CAPITAL}){{1,4}}"
)
# Private bodies named by a keyword: cooperatives, consortia, foundations, condominiums, farms.
_KEYWORD_BODY = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?:Cooperativa(?:[ ]Sociale|[ ]Agricola)?|Consorzio|Fondazione|Associazione"
    r"|Condominio|Az\.[ ]Agr\.|Azienda[ ]Agricola|Societ[aà][ ]Agricola|Cantina|Tenuta|Fattoria"
    # The same kinds of bodies in the other languages of the documents.
    r"|Baglio|Kanzlei|Caisse|Banque|Sparkasse|Raiffeisenkasse|Bank)[ ]+"
    rf"(?!(?i:via|viale|piazza|corso|largo|di|del|della)[ ]){_CAPITAL}"
    rf"(?:[ ](?:(?:di|del|della|e|&|des|du|de|von|der|van)[ ])?{_CAPITAL}){{0,4}}(?:[ ]{_FORM})?"
)
# Banks are private bodies (D7): "Banca Esempio", "Cassa di Risparmio Fittizia", "Cassa Rurale
# di Prova", "Istituto di Credito Generico".
_BANK_WORD = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ0-9'’-]{0,40}"
_BANK = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?:Banca|Banco|Cassa[ ]+(?:di[ ]+Risparmio|Rurale)|Istituto[ ]+di[ ]+Credito"
    rf"|Credito)(?:[ ](?:(?:di|del|della|dei|delle|e)[ ])?{_BANK_WORD}){{1,3}}"
)
# A sole proprietorship named "<activity> <place> di <surname> <name>": "Grafiche Benacensi di
# Tonoli Rino". Two capitalized words on each side of "di"; public bodies are excluded.
_OWNED_FIRM = re.compile(
    rf"(?<![A-Za-zÀ-ÿ'’]){_BANK_WORD}[ ]{_BANK_WORD}[ ]di[ ]{_BANK_WORD}[ ]{_BANK_WORD}"
    r"(?![A-Za-zÀ-ÿ0-9'’])"
)
_PUBLIC_WORDS = frozenset(
    {
        "tribunale", "corte", "procura", "comune", "provincia", "regione", "camera", "consiglio",
        "ordine", "giudice", "ufficio", "agenzia", "ministero", "prefettura", "questura",
        "università", "universita", "istituto", "cassa", "banca", "sezione", "archivio",
        "conservatoria", "collegio", "foro", "pace", "ordinario", "appello", "repubblica",
        "commercio", "stato", "azienda", "ospedale", "scuola", "liceo", "squadra", "mobile",
        "stazione", "compagnia", "comando", "reparto", "nucleo", "commissariato", "cancelleria",
        "segreteria", "tesoreria", "unep", "consolato", "ambasciata",
    }
)  # fmt: skip
# A legal form followed by a space, a comma or the end of the match.
_FORM_END = re.compile(rf"(?<=[ ,])(?:{_FORM}|{_FOREIGN_FORM})(?![A-Za-zÀ-ÿ0-9]){_STATUS}")
# Forms written without dots: the period after them closes the sentence.
_DOTLESS_END = re.compile(r"(?<![A-Za-zÀ-ÿ0-9.])(?i:srls?|spa|snc|sas|sdf)\.$")
_CAPITAL_START = re.compile(r"[A-ZÀ-Ý0-9]")
# Leading words that are part of the sentence, not of the name.
_LEADING = frozenset(
    {
        "contro", "con", "tra", "fra", "il", "lo", "la", "le", "i", "gli", "per", "da", "dalla",
        "alla", "della", "e", "società", "societa", "spett.le", "spettabile", "ditta", "a", "in",
        "nella", "verso", "presso", "tramite", "cliente", "fornitore", "conduttrice",
        "locatrice", "convenuta", "attrice", "ricorrente", "resistente", "committente",
    }
)  # fmt: skip

SCORE = 0.85


def _strip_leading(text: str, start: int, end: int) -> int:
    for word in re.finditer(r"\S+", text[start:end]):
        if word.group().casefold() not in _LEADING:
            return start + word.start()
    return end


def _closed(text: str, start: int, end: int) -> Span:
    """A span without the period that closes the sentence ("... Crippa & Vergani.")."""
    while end - 1 > start and text[end - 1] == ".":
        token = text[start:end].rsplit(None, 1)[-1]
        # An abbreviation keeps its period: "S.p.A.", "Inc.", "A.C.", but not a plain word.
        if token.count(".") > 1 or len(token) <= 3 or token.casefold() in _KEEP_PERIOD:
            break
        end -= 1
    return Span(EntityType.SOCIETA, start, end, SCORE)


_KEEP_PERIOD = frozenset({"inc.", "ltd.", "corp.", "coop.", "agr."})


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _WITH_FORM.finditer(text):
        # "Vega S.p.A. e Nova S.a.s.": a legal form inside the match closes a first company.
        start = match.start()
        for inner in _FORM_END.finditer(text, match.start(), match.end()):
            form_end = inner.end()
            if _DOTLESS_END.search(text, start, form_end) is not None:
                form_end -= 1
            first = _strip_leading(text, start, form_end)
            if first < form_end and _CAPITAL_START.match(text, first):
                spans.append(Span(EntityType.SOCIETA, first, form_end, SCORE))
            start = inner.end()
    for match in _OWNED_FIRM.finditer(text):
        words = {w.casefold() for w in match.group().split()}
        if not words & _PUBLIC_WORDS:
            spans.append(Span(EntityType.SOCIETA, match.start(), match.end(), SCORE))
    for match in _BANK.finditer(text):
        spans.append(Span(EntityType.SOCIETA, match.start(), match.end(), SCORE))
    for match in _FIRM.finditer(text):
        spans.append(_closed(text, match.start(), match.end()))
    for match in _LOWER_FIRM.finditer(text):
        spans.append(_closed(text, match.start(), match.end()))
    for match in _TRADE.finditer(text):
        words = {w.casefold().strip(".,") for w in match.group().split()}
        if not words & _PUBLIC_WORDS:
            spans.append(_closed(text, match.start(), match.end()))
    for match in _KEYWORD_BODY.finditer(text):
        words = {w.casefold().strip(".,") for w in match.group().split()}
        if not words & _PUBLIC_WORDS:
            spans.append(_closed(text, match.start(), match.end()))
    return spans

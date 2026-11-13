"""Support rule for companies (plan 006, D17): 1-6 words followed by a legal form.

"Alfa Costruzioni S.r.l.", "ROSSI MARIO & C. S.N.C.", "Beta soc. coop.": the legal form stays
in the span (LABELING.md). Also "Ditta individuale ..." and "Studio Legale/Associato ...", the
private bodies without a legal form that LABELING.md counts as companies.
"""

import re

from llw_anonymizer.entities import EntityType, Span

_WORD = r"(?:[A-ZÀ-Ý0-9][A-Za-zÀ-ÿ0-9'’.-]*|&|e|di|del|della|delle|dei|degli|d'|in)"
_CAPITAL = r"[A-ZÀ-Ý0-9][A-Za-zÀ-ÿ0-9'’.-]*"
_FORM = (
    r"(?i:(?:&\s?C\.\s)?(?:s\.?\s?r\.?\s?l\.?(?:\s?s\.?)?|s\.?\s?p\.?\s?a\.?|s\.?\s?a\.?\s?s\.?"
    r"|s\.?\s?n\.?\s?c\.?|s\.\s?s\.|s\.?\s?c\.?\s?a\.?\s?r\.?\s?l\.?|soc\.?\s?coop\.?(?:\s?a\s?r\.?\s?l\.?)?"
    r"|societ[aà]\s+cooperativa|societ[aà]\s+semplice)|&\s?C\.)"
)
_WITH_FORM = re.compile(
    rf"(?<![A-Za-zÀ-ÿ0-9]){_CAPITAL}(?:[ ]{_WORD}){{0,5}}[ ,]+{_FORM}(?![A-Za-zÀ-ÿ0-9])"
)
_FIRM = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?i:ditta(?:\s+individuale)?|studio\s+(?:legale|associato|tecnico|notarile"
    rf"|commerciale|professionale)(?:\s+associato)?)[ ]+{_CAPITAL}(?:[ ](?:&[ ])?{_CAPITAL}){{0,3}}"
)
# Banks are private bodies (D7): "Banca Esempio", "Cassa di Risparmio Fittizia", "Cassa Rurale
# di Prova", "Istituto di Credito Generico".
_BANK_WORD = r"[A-ZÀ-Ý][A-Za-zÀ-ÿ0-9'’-]*"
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
        "commercio", "stato", "azienda", "ospedale", "scuola", "liceo",
    }
)  # fmt: skip
# A legal form followed by a space, a comma or the end of the match.
_FORM_END = re.compile(rf"(?<=[ ,]){_FORM}(?![A-Za-zÀ-ÿ0-9])")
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


def find(text: str) -> list[Span]:
    spans: list[Span] = []
    for match in _WITH_FORM.finditer(text):
        # "Vega S.p.A. e Nova S.a.s.": a legal form inside the match closes a first company.
        start = match.start()
        for inner in _FORM_END.finditer(text, match.start(), match.end()):
            first = _strip_leading(text, start, inner.end())
            if first < inner.end() and _CAPITAL_START.match(text, first):
                spans.append(Span(EntityType.SOCIETA, first, inner.end(), SCORE))
            start = inner.end()
    for match in _OWNED_FIRM.finditer(text):
        words = {w.casefold() for w in match.group().split()}
        if not words & _PUBLIC_WORDS:
            spans.append(Span(EntityType.SOCIETA, match.start(), match.end(), SCORE))
    for match in _BANK.finditer(text):
        spans.append(Span(EntityType.SOCIETA, match.start(), match.end(), SCORE))
    for match in _FIRM.finditer(text):
        spans.append(Span(EntityType.SOCIETA, match.start(), match.end(), SCORE))
    return spans

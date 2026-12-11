"""Markdown preview of a draft (F-11): the exact text that will leave the studio.

Pure function, no logging. Every message of the payload is rendered as a block quote in which
EVERY ASCII punctuation character is backslash-escaped (brackets: numeric references), spaces
other than single separators become `&nbsp;`, control and exotic spaces become numeric
references and lines end with two
spaces. The rendering is therefore reversible: `decode_blocks` (used by the tests, and by
nothing else) gives back the payload messages character for character. Pseudonyms `[TYPE_N]`
are shown as inline code. Nothing is rendered from offsets: no offset leaves the core.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from llw_core.cloud.anonymizer_client import TOKEN
from llw_core.cloud.store import MappingRow

_PUNCT = "".join(chr(c) for c in range(33, 127) if not chr(c).isalnum())
_REF = re.compile(r"&(?:nbsp|#([0-9]{1,7}));")

TYPE_NAMES = {
    "PERSONA": ("persona", "persone"),
    "CF": ("codice fiscale", "codici fiscali"),
    "PIVA": ("partita IVA", "partite IVA"),
    "IBAN": ("IBAN", "IBAN"),
    "RG": ("numero di ruolo", "numeri di ruolo"),
    "TARGA": ("targa", "targhe"),
    "TELEFONO": ("telefono", "telefoni"),
    "EMAIL": ("indirizzo email", "indirizzi email"),
    "DATA_NASCITA": ("data di nascita", "date di nascita"),
    "SOCIETA": ("società", "società"),
    "INDIRIZZO": ("indirizzo", "indirizzi"),
}
WARNING_TEXT = (
    "**Controllare con attenzione prima di premere «Approva e invia».** Il sistema può non "
    "mascherare iniziali (per esempio «M. Rossi»), nomi scritti in ordine inverso o società "
    "senza forma giuridica. Eventuali allegati non vengono inviati."
)


@dataclass(frozen=True)
class PreviewInput:
    draft_id: str
    messages: list[dict[str, str]] = field(repr=False)
    mapping: list[MappingRow]
    counts: dict[str, int]
    expires_at: float
    payload_sha256: str = ""
    manual_added: int = 0
    manual_removed: int = 0
    include_legend: bool = True
    # Local legend of the archive sources ("S1 -> file, page"): always shown when there are any
    # (plan 009, D12); outside the payload and outside the fingerprint, like the pseudonym legend.
    sources_legend: tuple[str, ...] = field(default=(), repr=False)
    # First line of the preview in a practice (plan 010, D9): local only, not a quoted block, not
    # in the payload and not in the fingerprint.
    practice_header: str = field(default="", repr=False)


def _encode_char(ch: str) -> str:
    if ch in "[]":
        # A backslash escape is not enough in Open WebUI: its Markdown dropped the brackets of
        # `\[S1\]`. A numeric reference renders the literal character (decoded by `_REF`).
        return f"&#{ord(ch)};"
    if ch in _PUNCT:
        return "\\" + ch
    code = ord(ch)
    if ch == " ":
        return ch
    if ch.isascii() and ch.isalnum():
        return ch
    category = unicodedata.category(ch)
    if category in ("Cc", "Zs", "Zl", "Zp", "Cf"):
        return f"&#{code};"
    return ch


def encode_text(text: str, *, highlight: bool = True) -> str:
    """Encode one message (possibly multi-line) as the lines of a block quote."""
    lines = text.split("\n")
    out: list[str] = []
    for index, line in enumerate(lines):
        atoms: list[tuple[str, str]] = []
        pos = 0
        for match in TOKEN.finditer(line) if highlight else ():
            atoms.extend(("ch", c) for c in line[pos : match.start()])
            atoms.append(("tok", match.group(0)))
            pos = match.end()
        atoms.extend(("ch", c) for c in line[pos:])
        pieces: list[str] = []
        for i, (kind, value) in enumerate(atoms):
            if kind == "tok":
                pieces.append(f"`{value}`")
            elif value == " ":
                before = i > 0 and atoms[i - 1] != ("ch", " ")
                after = i + 1 < len(atoms) and atoms[i + 1] != ("ch", " ")
                pieces.append(" " if before and after else "&nbsp;")
            else:
                pieces.append(_encode_char(value))
        body = "".join(pieces)
        if body and index < len(lines) - 1:
            body += "  "
        out.append("> " + body if body else ">")
    return "\n".join(out)


def _decode_line(line: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line) and line[i + 1] in _PUNCT:
            out.append(line[i + 1])
            i += 2
            continue
        if ch == "`":
            end = line.find("`", i + 1)
            if end > i and TOKEN.fullmatch(line[i + 1 : end]):
                out.append(line[i + 1 : end])
                i = end + 1
                continue
        match = _REF.match(line, i)
        if match:
            out.append(" " if match.group(1) is None else chr(int(match.group(1))))
            i = match.end()
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def decode_blocks(markdown: str) -> list[str]:
    """Inverse of `encode_text` over a whole preview: one string per quoted message."""
    blocks: list[list[str]] = []
    in_block = False
    for line in markdown.split("\n"):
        if line.startswith(">"):
            if not in_block:
                blocks.append([])
                in_block = True
            blocks[-1].append(line[2:] if line.startswith("> ") else "")
        else:
            in_block = False
    decoded: list[str] = []
    for lines in blocks:
        parts = []
        for index, raw in enumerate(lines):
            if index < len(lines) - 1 and raw.endswith("  "):
                raw = raw[:-2]
            parts.append(_decode_line(raw))
        decoded.append("\n".join(parts))
    return decoded


def summary(counts: dict[str, int]) -> str:
    if not counts:
        return "nessun dato mascherato"
    parts = []
    for kind in sorted(counts):
        singular, plural = TYPE_NAMES.get(kind, (kind.lower(), kind.lower()))
        parts.append(f"{counts[kind]} {singular if counts[kind] == 1 else plural}")
    return ", ".join(parts)


def _label(index: int, total: int, role: str, message: str) -> str:
    if index == 0 and role == "system":
        return "Istruzioni di sistema (fisse)"
    if role == "system":
        return "Brani dell'archivio inclusi (anonimizzati)"
    if index == total - 1:
        return "Messaggio che verrà inviato"
    return "Messaggio precedente della conversazione" if role == "user" else "Risposta precedente"


def _cell(text: str) -> str:
    return "".join(_encode_char(c) if c != "\n" else " " for c in text)


def render(inp: PreviewInput) -> str:
    total = len(inp.messages)
    out = [f"{inp.practice_header}", ""] if inp.practice_header else []
    out += [
        "### Anteprima: testo che verrà inviato al cloud",
        "",
        "**Nessun dato è ancora stato inviato.** Sotto c'è il testo esatto che uscirà dallo "
        "studio, con i dati identificativi sostituiti da segnaposto.",
        "",
        f"**Mascherato:** {summary(inp.counts)}.",
    ]
    if inp.manual_added or inp.manual_removed:
        out.append(
            f"Correzioni manuali: {inp.manual_added} aggiunte, {inp.manual_removed} rimosse."
        )
    out.append("")
    for index, message in enumerate(inp.messages):
        role, content = message["role"], message["content"]
        label = _label(index, total, role, content)
        block = encode_text(content, highlight=index != 0)
        if index == total - 1:
            out += [f"**{label}**", "", block, ""]
        else:
            out += [f"<details><summary>{label}</summary>", "", block, "", "</details>", ""]
    if inp.sources_legend:
        out += [
            "**Fonti dell'archivio incluse nell'invio** (visibili solo su questo computer: "
            "nel testo inviato compaiono solo le sigle S1, S2, ...):",
            "",
            *(f"- {_cell(line)}" for line in inp.sources_legend),
            "",
        ]
    if inp.include_legend and inp.mapping:
        out += [
            "<details><summary>Legenda segnaposto (visibile solo su questo computer)</summary>",
            "",
            "| Segnaposto | Tipo | Valore reale |",
            "|---|---|---|",
        ]
        for row in inp.mapping:
            out.append(f"| `{row.pseudonym}` | {row.type} | {_cell(row.value)} |")
        out += ["", "</details>", ""]
    out += [WARNING_TEXT, "", "---", f"Bozza {inp.draft_id} · impronta {inp.payload_sha256}"]
    return "\n".join(out)


def encode_cell(text: str) -> str:
    """Text safe inside one Markdown line (plan 010, D9): same encoding as the preview cells."""
    return _cell(text)


def decode_cell(text: str) -> str:
    """Inverse of ``encode_cell``."""
    return _decode_line(text)

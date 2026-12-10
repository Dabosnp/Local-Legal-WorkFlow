"""The message shown after the approval (plan 010, step 9; D12, T-51).

Pure function, no logging, computed after the answer of the cloud: it never influences what is
sent. The answer comes first, then ONE collapsible block with the text that was sent (the
approved preview), so the answer is visible without scrolling past a long preview. Nothing is
shown here that was not already in the preview the user approved: the quoted messages of the
payload, the local legend of the sources and, when enabled, the legend of the placeholders.
"""

from collections.abc import Sequence

from llw_core.cloud.preview import _cell, _label, encode_text
from llw_core.cloud.store import MappingRow

TITLE = "Risposta del cloud (nomi ripristinati su questo computer)"
SENT_TITLE = "Testo inviato al cloud (anteprima approvata)"


def render_approved(
    *,
    practice_header: str,
    answer: str,
    warnings: Sequence[str],
    messages: Sequence[dict[str, str]],
    sources_legend: Sequence[str],
    mapping: Sequence[MappingRow],
    include_legend: bool,
    draft_id: str,
    payload_sha256: str,
    audit_seq: int,
) -> str:
    out: list[str] = []
    if practice_header:
        out += [practice_header, ""]
    out += [f"**{TITLE}**", "", answer]
    for warning in warnings:
        out += ["", f"**Attenzione:** {warning}"]
    out += ["", f"<details><summary>{SENT_TITLE}</summary>", ""]
    total = len(messages)
    for index, message in enumerate(messages):
        label = _label(index, total, message["role"], message["content"])
        out += [f"**{label}**", "", encode_text(message["content"], highlight=index != 0), ""]
    if sources_legend:
        out += [
            "**Fonti dell'archivio incluse nell'invio** (visibili solo su questo computer):",
            "",
            *(f"- {_cell(line)}" for line in sources_legend),
            "",
        ]
    if include_legend and mapping:
        out += ["**Legenda segnaposto** (visibile solo su questo computer):", ""]
        out += ["| Segnaposto | Tipo | Valore reale |", "|---|---|---|"]
        out += [f"| `{r.pseudonym}` | {r.type} | {_cell(r.value)} |" for r in mapping]
        out.append("")
    out += [
        "</details>",
        "",
        "---",
        f"Bozza {draft_id} · impronta {payload_sha256} · registro n. {audit_seq}",
    ]
    return "\n".join(out)

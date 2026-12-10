"""Full message shown after the approval (plan 010, step 9; D12, T-51)."""

from llw_core.cloud.display import render_approved
from llw_core.cloud.preview import decode_blocks
from llw_core.cloud.store import MappingRow

HEADER = "**Pratica in uso:** Rossi (sottocartelle comprese)"
MESSAGES = [
    {"role": "system", "content": "Istruzioni fisse."},
    {"role": "system", "content": "Brani:\n\n[S1]\nIl [PERSONA_1] ha versato mille euro."},
    {"role": "user", "content": "quanto ha versato [PERSONA_1]?"},
]


def render(**kw: object) -> str:
    base: dict[str, object] = {
        "practice_header": HEADER,
        "answer": "Ha versato mille euro [1].\n\nFonti verificate:\n[1] Rossi/a.pdf, pag. 2",
        "warnings": ["w1"],
        "messages": MESSAGES,
        "sources_legend": ("S1 → Rossi/a.pdf, pag. 2",),
        "mapping": [MappingRow("[PERSONA_1]", "PERSONA", "Mario Rossi")],
        "include_legend": True,
        "draft_id": "11111111-2222-3333-4444-555555555555",
        "payload_sha256": "ab" * 32,
        "audit_seq": 7,
    }
    base.update(kw)
    return render_approved(**base)  # type: ignore[arg-type]


def test_the_message_has_the_fixed_order() -> None:
    md = render()
    order = [
        md.index(HEADER),
        md.index("Risposta del cloud (nomi ripristinati su questo computer)"),
        md.index("Ha versato mille euro [1]."),
        md.index("**Attenzione:** w1"),
        md.index("<details><summary>Testo inviato al cloud (anteprima approvata)</summary>"),
        md.index("Bozza 11111111-2222-3333-4444-555555555555"),
    ]
    assert order == sorted(order) and md.startswith(HEADER + "\n\n")
    assert md.rstrip().endswith("impronta " + "ab" * 32 + " · registro n. 7")


def test_there_is_exactly_one_details_block_and_it_is_closed() -> None:
    md = render()
    assert md.count("<details") == 1 and md.count("</details>") == 1
    assert md.index("</details>") < md.index("Bozza 1111")


def test_the_sent_text_is_the_payload_and_nothing_else() -> None:
    md = render()
    assert decode_blocks(md) == [m["content"] for m in MESSAGES]


def test_sources_and_placeholder_legends_are_inside_the_block() -> None:
    md = render()
    block = md[md.index("<details") : md.index("</details>")]
    assert "S1 →" in block.replace("\\", "") and "Mario Rossi" in block and "[PERSONA_1]" in block
    off = render(include_legend=False)
    assert "Mario Rossi" not in off and "Legenda" not in off


def test_without_a_practice_or_warnings_the_message_starts_with_the_answer_title() -> None:
    md = render(practice_header="", warnings=[], sources_legend=())
    assert md.startswith("**Risposta del cloud (nomi ripristinati su questo computer)**")
    assert "Attenzione" not in md and "Fonti dell'archivio" not in md


def test_without_mapping_or_sources_the_block_has_only_the_sent_text() -> None:
    md = render(mapping=[], sources_legend=())
    block = md[md.index("<details") : md.index("</details>")]
    assert "Legenda" not in block and "| Segnaposto" not in block and "Fonti" not in block
    assert decode_blocks(md) == [m["content"] for m in MESSAGES]

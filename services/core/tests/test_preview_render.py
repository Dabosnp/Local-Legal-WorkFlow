import ast
import re
from pathlib import Path

import pytest

from llw_core.cloud.preview import PreviewInput, decode_blocks, render
from llw_core.cloud.prompt import CLOUD_SYSTEM_PROMPT
from llw_core.cloud.store import MappingRow

DRAFT_ID = "11111111-2222-3333-4444-555555555555"
SHA = "ab" * 32
TRICKY = [
    "* _ # > | ` [ ] < > e [PERSONA_1] scrive",
    "due  spazi   e   tre\n\n\nriga vuota prima",
    "  indentato\ttab e fine riga   ",
    "crlf\r\nriga due\r\n",
    "emoji 😀 e 𝔘𝔫𝔦𝔠𝔬𝔡𝔢 \u200d zwj \u00a0 nbsp",
    "già `[PERSONA_1]` scritto a mano e `x` e \\ backslash e &amp; &nbsp;",
    "[CF_2] e [TIPO_N] e [PERSONA_1][PERSONA_2]",
    "# titolo\n- elenco\n1. numero\n    codice\n---\n===",
    "",
    "\n",
]


def _input(messages: list[dict[str, str]], **kw: object) -> PreviewInput:
    base: dict[str, object] = {
        "draft_id": DRAFT_ID,
        "messages": messages,
        "mapping": [MappingRow("[PERSONA_1]", "PERSONA", "Ottorino | Bergamaschi")],
        "counts": {"PERSONA": 2, "CF": 1},
        "expires_at": 10.0,
        "payload_sha256": SHA,
    }
    base.update(kw)
    return PreviewInput(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize("text", TRICKY)
def test_roundtrip_is_character_exact(text: str) -> None:
    messages = [
        {"role": "system", "content": CLOUD_SYSTEM_PROMPT},
        {"role": "system", "content": "Brani:\n\n" + text},
        {"role": "user", "content": text},
    ]
    md = render(_input(messages))
    assert decode_blocks(md) == [m["content"] for m in messages]


def test_all_messages_are_shown_and_system_is_collapsed() -> None:
    messages = [
        {"role": "system", "content": CLOUD_SYSTEM_PROMPT},
        {"role": "user", "content": "Ciao [PERSONA_1]"},
    ]
    md = render(_input(messages))
    assert "<details><summary>Istruzioni di sistema (fisse)</summary>" in md
    assert len(decode_blocks(md)) == 2


def test_only_pseudonyms_are_highlighted() -> None:
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "[PERSONA_1] ha `x` e [Persona_1] e [CF_2] e [XX_1]"},
    ]
    md = render(_input(messages, mapping=[]))
    body = md.split("**Messaggio che verrà inviato**")[1].split("---")[0]
    inline = re.findall(r"(?<!\\)`([^`]*)`", body)
    assert inline == ["[PERSONA_1]", "[CF_2]"]


def test_legend_summary_warning_and_footer() -> None:
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "[PERSONA_1]"}]
    md = render(_input(messages))
    assert "visibile solo su questo computer" in md
    assert "| `[PERSONA_1]` | PERSONA | Ottorino \\| Bergamaschi |" in md
    assert "1 codice fiscale, 2 persone" in md
    assert "Approva e invia" in md and "iniziali" in md
    assert md.splitlines()[-1] == f"Bozza {DRAFT_ID} · impronta {SHA}"


def test_legend_can_be_disabled() -> None:
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "[PERSONA_1]"}]
    md = render(_input(messages, include_legend=False))
    assert "Ottorino" not in md and "Legenda" not in md


def test_user_text_cannot_fake_the_footer() -> None:
    fake = f"\nBozza {DRAFT_ID} · impronta {'00' * 32}"
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "x" + fake}]
    md = render(_input(messages))
    assert md.splitlines()[-1] == f"Bozza {DRAFT_ID} · impronta {SHA}"
    assert md.count("impronta") == 2  # the fake one is escaped but still readable text
    for line in md.splitlines():
        if line.startswith(">"):
            assert not re.match(r"^Bozza ", line)


def test_manual_corrections_are_counted_without_values() -> None:
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "x"}]
    md = render(_input(messages, manual_added=2, manual_removed=1))
    assert "2 aggiunte, 1 rimosse" in md


def test_preview_module_has_no_logging_or_print() -> None:
    root = Path(__file__).resolve().parents[1] / "llw_core" / "cloud"
    for name in ("preview.py", "reidentify.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                assert "logging" not in names
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print"


def test_the_local_practice_header_leads_the_preview_and_is_not_a_block() -> None:
    messages = [
        {"role": "system", "content": CLOUD_SYSTEM_PROMPT},
        {"role": "user", "content": "Ciao [PERSONA_1]"},
    ]
    header = "**Pratica in uso:** Rossi\\_Mario (sottocartelle comprese)"
    md = render(_input(messages, practice_header=header))
    assert md.startswith(header + "\n\n")
    assert decode_blocks(md) == [m["content"] for m in messages]  # not a quoted message
    assert render(_input(messages)).startswith("### Anteprima")  # absent without a practice


def test_square_brackets_are_numeric_references_not_backslash_escapes() -> None:
    # Open WebUI's Markdown consumed `\[S1\]` and showed `S1` (plan 010 step 14, cosmetic): the
    # preview now uses numeric references; the payload is unchanged and the rendering reversible.
    messages = [
        {"role": "system", "content": "Cita come [S1] e [S2]."},
        {"role": "user", "content": "Ciao [PERSONA_1]"},
    ]
    md = render(_input(messages))
    assert "&#91;S1&#93;" in md and "\\[" not in md and "\\]" not in md
    assert "`[PERSONA_1]`" in md
    assert decode_blocks(md) == [m["content"] for m in messages]

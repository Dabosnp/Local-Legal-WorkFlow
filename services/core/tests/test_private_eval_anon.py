"""Private anonymizer recall on synthetic excerpts (plan 010, step 12; D16, INV-5, INV-7)."""

import asyncio
from pathlib import Path
from uuid import uuid4

import pytest

from llw_core.rag.private_eval import (
    PrivateEvalError,
    format_anon_report,
    load_anon_values,
    measure_anon,
    value_remains,
)

HEADER = "file;valore;tipo\n"


def setup(tmp_path: Path, csv_body: str, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "valori.csv").write_text(HEADER + csv_body, encoding="utf-8")
    return tmp_path / "valori.csv"


def test_values_are_compared_normalised_and_as_whole_words() -> None:
    assert value_remains("Mario Rossi", "ha scritto MARIO   rossi ieri")
    assert value_remains("Perché", "il perche e chiaro")
    assert not value_remains("Rossi", "Rossini e altri")
    assert not value_remains("Rossi", "[PERSONA_1] ha scritto")


def test_recall_per_type_and_blocked_documents(tmp_path: Path) -> None:
    csv_path = setup(
        tmp_path,
        "a.txt;Mario Rossi;PERSONA\na.txt;ABCDEF12G34H567I;CF\nb.txt;Via Roma 1;INDIRIZZO\n"
        "c.txt;Zeta Srl;MISTERO\n",
        {"a.txt": "x", "b.txt": "y", "c.txt": "z"},
    )
    values = load_anon_values(csv_path, tmp_path)

    async def analyze(text: str) -> str | None:
        return {
            "x": "[PERSONA_1] e ABCDEF12G34H567I",
            "y": None,
            "z": "[SOCIETA_1]",
        }[text]

    summary = asyncio.run(measure_anon(tmp_path, values, analyze))
    assert summary["documents"] == 3 and summary["blocked"] == 1
    assert summary["values"] == 3 and summary["left"] == 1
    assert summary["per_type"]["PERSONA"]["recall"] == 1.0
    assert summary["per_type"]["CF"] == {"values": 1, "left": 1, "recall": 0.0}
    assert "ALTRO" in summary["per_type"] and "MISTERO" not in summary["per_type"]


def test_report_has_counts_only(tmp_path: Path) -> None:
    marker = f"MARKER-PII-{uuid4()}"
    csv_path = setup(tmp_path, f"{marker}.txt;{marker};{marker}\n", {f"{marker}.txt": marker})
    values = load_anon_values(csv_path, tmp_path)

    async def analyze(text: str) -> str | None:
        return text  # nothing anonymised

    printed = "\n".join(format_anon_report(asyncio.run(measure_anon(tmp_path, values, analyze))))
    if marker in printed:
        pytest.fail("il report a video contiene un dato privato")
    assert "ALTRO: values=1 left=1 recall=0.0" in printed


@pytest.mark.parametrize("name", ["../x.txt", "sub/x.txt", "..\\x.txt", ".nascosto"])
def test_file_names_cannot_leave_the_folder(tmp_path: Path, name: str) -> None:
    csv_path = setup(tmp_path, f"{name};valore;CF\n", {})
    with pytest.raises(PrivateEvalError, match="riga 2"):
        load_anon_values(csv_path, tmp_path)


def test_missing_excerpt_and_empty_file_are_reported_by_line(tmp_path: Path) -> None:
    csv_path = setup(tmp_path, "a.txt;valore;CF\n", {})
    with pytest.raises(PrivateEvalError, match="riga 2: estratto non trovato"):
        load_anon_values(csv_path, tmp_path)
    csv_path = setup(tmp_path, "", {})
    with pytest.raises(PrivateEvalError, match="nessun valore"):
        load_anon_values(csv_path, tmp_path)

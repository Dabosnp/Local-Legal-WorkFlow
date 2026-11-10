"""INV-1 / INV-11, anonymizer part: /analyze never answers 200 in this phase.

Without the NER model (plan 006) person names would not be masked, so a 200 produced by the
rules alone would defeat fail-closed. There is no switch: no flag, no variable, no extra route.
The core part of INV-1 and INV-11 (no cloud sending without approval) arrives with phase 5.
When plan 006 wires the pipeline into /analyze it must replace the static import check below
with its own fail-closed test.
"""

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from llw_anonymizer.main import create_app
from llw_eval_anon import synth_codes

ROOT = Path(__file__).resolve().parents[2]
MAIN = ROOT / "services" / "anonymizer" / "llw_anonymizer" / "main.py"

CF = synth_codes.codice_fiscale("Verdi", "Luca", 1990, 5, 17, False, "F205")
IBAN = synth_codes.iban_it("99001", "00100", "000012345678")
PIVA = synth_codes.partita_iva(1234567, 100)
TEXT = f"cf {CF} iban {IBAN} P.IVA {PIVA} mail a.b@example.com tel. 333 1234567"
STUB = {"error": "not_implemented", "stub": True}


def _post(client: TestClient) -> None:
    response = client.post("/analyze", json={"text": TEXT, "conversation_id": "c1"})
    assert response.status_code == 501
    assert response.json() == STUB
    for value in (CF, IBAN, PIVA, "a.b@example.com", "333 1234567"):
        if value in response.text:
            pytest.fail("un valore compare nel corpo della risposta")


def test_analyze_with_valid_entities_is_501() -> None:
    _post(TestClient(create_app()))


@pytest.mark.parametrize(
    ("name", "value"),
    [("ANON_RULES_ONLY", "1"), ("ANONYMIZER_MODE", "rules"), ("ENABLE_ANALYZE", "1")],
)
def test_no_environment_switch_enables_analyze(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    _post(TestClient(create_app()))


def test_main_does_not_import_rules_or_pseudonymizer() -> None:
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
            names += [f"{node.module}.{a.name}" for a in node.names]
        for name in names:
            if name.startswith(("llw_anonymizer.rules", "llw_anonymizer.pseudonymize")):
                pytest.fail("main.py importa le regole o il pseudonimizzatore")


def test_routes_are_only_health_and_analyze() -> None:
    paths = {getattr(route, "path", "") for route in create_app().routes}
    assert paths == {"/health", "/analyze"}

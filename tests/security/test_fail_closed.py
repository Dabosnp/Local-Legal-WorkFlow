"""INV-1 / INV-11, anonymizer part: /analyze answers 200 only with model + rules (plan 006).

The 501 tests of plan 005 are replaced, not removed (mapping in the plan 006 Log, step 11):
- "valid entities -> 501" became: no model loaded (the default in this environment, without
  torch) -> 503; backend raising -> 500; slow backend -> 504; spans outside the text -> 500;
  rules raising -> 500; anti-leak check violated -> 500. Never a value in the body.
- "no environment variable enables /analyze" stays, with more variables and a failing backend.
- "main.py does not import rules and pseudonymizer" became: a 200 requires that both
  ``rules.detect`` and ``backend.predict`` ran in the same request, and importing
  ``llw_anonymizer.main`` never loads torch.
- "routes are only /health and /analyze" is unchanged.
The core part of INV-1 and INV-11 (no cloud sending without approval) is in
``test_fail_closed_core.py``.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.main import create_app
from llw_anonymizer.ner import NerBackend, NerError
from llw_anonymizer.settings import Settings
from llw_eval_anon import synth_codes

ROOT = Path(__file__).resolve().parents[2]
ANON = ROOT / "services" / "anonymizer"

CF = synth_codes.codice_fiscale("Verdi", "Luca", 1990, 5, 17, False, "F205")
IBAN = synth_codes.iban_it("99001", "00100", "000012345678")
PIVA = synth_codes.partita_iva(1234567, 100)
NAME = "Ottorino Bergamaschi"
TEXT = f"{NAME} cf {CF} iban {IBAN} P.IVA {PIVA} mail a.b@example.com tel. 333 1234567"
VALUES = (NAME, CF, IBAN, PIVA, "a.b@example.com", "333 1234567")


class _Names:
    """Marks every occurrence of NAME as a person."""

    def __init__(self) -> None:
        self.calls = 0

    def predict(self, text: str) -> list[Span]:
        self.calls += 1
        spans = []
        start = text.find(NAME)
        while start >= 0:
            spans.append(Span(EntityType.PERSONA, start, start + len(NAME), 0.9, "model"))
            start = text.find(NAME, start + 1)
        return spans


class _Raising:
    def predict(self, text: str) -> list[Span]:
        raise NerError()


class _Slow:
    def __init__(self) -> None:
        self.release = threading.Event()

    def predict(self, text: str) -> list[Span]:
        self.release.wait(timeout=10)
        return []


class _OutOfText:
    def predict(self, text: str) -> list[Span]:
        return [Span(EntityType.PERSONA, 0, len(text) + 1, 0.9, "model")]


class _FirstOnly:
    def predict(self, text: str) -> list[Span]:
        start = text.find(NAME)
        return [Span(EntityType.PERSONA, start, start + len(NAME), 0.9, "model")]


def _app(backend: NerBackend | None, timeout_s: float = 5.0) -> FastAPI:
    def loader(_: Settings) -> NerBackend:
        if backend is None:
            raise NerError()
        return backend

    settings = Settings(model_dir="unused", analyze_timeout_s=timeout_s)
    return create_app(settings=settings, backend_loader=loader, load_in_background=False)


def _default_app() -> FastAPI:
    settings = Settings(model_dir=str(ROOT / "missing-model"))
    return create_app(settings=settings, load_in_background=False)


def _post(app: FastAPI, text: str = TEXT) -> tuple[int, dict[str, object], str]:
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/analyze", json={"text": text, "conversation_id": "c1"})
    return response.status_code, response.json(), response.text


def _no_values(body: str) -> None:
    for value in VALUES:
        if value in body:
            pytest.fail("un valore compare nel corpo della risposta")


def test_default_backend_without_torch_or_weights_is_503() -> None:
    status, body, raw = _post(_default_app())
    assert (status, body) == (503, {"error": "model_unavailable"})
    _no_values(raw)


def test_backend_raising_is_500() -> None:
    status, body, raw = _post(_app(_Raising()))
    assert (status, body) == (500, {"error": "analysis_failed"})
    _no_values(raw)


def test_slow_backend_is_504() -> None:
    slow = _Slow()
    try:
        status, body, raw = _post(_app(slow, timeout_s=0.3))
    finally:
        slow.release.set()
    assert (status, body) == (504, {"error": "timeout"})
    _no_values(raw)


def test_spans_outside_the_text_are_500() -> None:
    status, body, raw = _post(_app(_OutOfText()))
    assert (status, body) == (500, {"error": "analysis_failed"})
    _no_values(raw)


def test_rules_raising_is_500(monkeypatch: pytest.MonkeyPatch) -> None:
    from llw_anonymizer import rules

    def broken(text: str) -> list[Span]:
        raise rules.RulesError()

    monkeypatch.setattr(rules, "detect", broken)
    status, body, raw = _post(_app(_Names()))
    assert (status, body) == (500, {"error": "analysis_failed"})
    _no_values(raw)


def test_leak_check_violated_is_500(monkeypatch: pytest.MonkeyPatch) -> None:
    from llw_anonymizer import pipeline

    # Both propagations off: the second occurrence stays in clear and the check must catch it.
    monkeypatch.setattr(pipeline, "_propagate", lambda text, spans: [])
    monkeypatch.setattr(pipeline, "_name_parts", lambda text, spans, known: [])
    status, body, raw = _post(_app(_FirstOnly()), f"{NAME} e ancora {NAME}")
    assert (status, body) == (500, {"error": "analysis_failed"})
    _no_values(raw)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ANON_RULES_ONLY", "1"),
        ("ANONYMIZER_MODE", "rules"),
        ("ENABLE_ANALYZE", "1"),
        ("ANON_DISABLE_MODEL", "1"),
    ],
)
def test_no_environment_switch_enables_analyze(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    for app in (_app(_Raising()), _app(None), _default_app()):
        status, _, raw = _post(app)
        assert status != 200
        _no_values(raw)


def test_200_only_when_rules_and_model_ran_in_the_same_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from llw_anonymizer import rules

    calls = {"detect": 0}
    original = rules.detect

    def spy(text: str) -> list[Span]:
        calls["detect"] += 1
        return original(text)

    monkeypatch.setattr(rules, "detect", spy)
    backend = _Names()
    status, body, _ = _post(_app(backend))
    assert status == 200
    assert calls["detect"] == 1 and backend.calls == 1
    text = str(body["pseudonymized_text"])
    for value in VALUES:
        if value in text:
            pytest.fail("valore in chiaro nel testo pseudonimizzato")


def test_importing_main_never_loads_torch() -> None:
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import llw_anonymizer.main; "
        "sys.exit(1 if 'torch' in sys.modules or 'transformers' in sys.modules else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code, str(ANON)], check=False)
    assert result.returncode == 0


def test_routes_are_only_health_and_analyze() -> None:
    paths = {getattr(route, "path", "") for route in create_app().routes}
    assert paths == {"/health", "/analyze"}

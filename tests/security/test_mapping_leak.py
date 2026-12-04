"""INV-4 (anonymizer part): the mapping table and the detected values never leak.

Checked here: repr/str/format of the objects that hold values, logs and output produced while
running the rules over the whole synthetic corpus, exception messages, and (by AST) the absence
of `logging` and `print` in the rule and pseudonymization modules. The core and the registry
parts of INV-4 are in ``test_mapping_leak_core.py``.
"""

import ast
import importlib
import logging
from pathlib import Path

import pytest
from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.models import KnownEntity, MappingEntry
from llw_anonymizer.ner import NerError
from llw_anonymizer.pipeline import AnalysisError, AnalysisResult, analyze
from llw_anonymizer.pseudonymize import (
    PseudonymizationError,
    PseudonymizationResult,
    pseudonymize,
)
from llw_anonymizer.rules import RulesError, cf, detect
from llw_eval_anon import synth_codes
from llw_eval_anon.gold import GoldEntity, load_gold

ROOT = Path(__file__).resolve().parents[2]
ANON = ROOT / "services" / "anonymizer" / "llw_anonymizer"
GOLD = ROOT / "eval" / "anonymization" / "gold_entities.json"

CF_VALUE = synth_codes.codice_fiscale("Verdi", "Luca", 1990, 5, 17, False, "F205")
IBAN_VALUE = synth_codes.iban_it("99001", "00100", "000012345678")
TEXT = f"cf {CF_VALUE} iban {IBAN_VALUE} fine"


class _NoModel:
    def predict(self, text: str) -> list[Span]:
        return []


class _Leaky:
    def predict(self, text: str) -> list[Span]:
        raise ValueError(CF_VALUE)


def _no(value: str, *containers: str) -> None:
    for text in containers:
        if value in text:
            pytest.fail("un valore compare dove non dovrebbe")


def test_repr_str_format_hide_values() -> None:
    result = pseudonymize(TEXT, detect(TEXT))
    entry = MappingEntry(pseudonym="[CF_1]", type="CF", value=CF_VALUE)
    span = Span(EntityType.CF, 3, 19, 1.0)
    model_span = Span(EntityType.PERSONA, 3, 19, 0.9, "model")
    gold = GoldEntity(type="CF", start=3, end=19, value=CF_VALUE, variant="plain")
    known = KnownEntity(type=EntityType.CF, value=CF_VALUE, pseudonym="[CF_1]")
    analysis = analyze(TEXT, [known], _NoModel())
    assert isinstance(analysis, AnalysisResult)
    objects = (result, entry, span, model_span, gold, known, analysis, analysis.mapping)
    for obj in (*objects, result.mapping, result.spans):
        for rendered in (repr(obj), str(obj), f"{obj}", format(obj, "")):
            _no(CF_VALUE, rendered)
            _no(IBAN_VALUE, rendered)
    assert isinstance(result, PseudonymizationResult)


def test_corpus_run_is_silent(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    gold = load_gold(GOLD)
    values = {e.value for d in gold.documents for e in d.entities}
    root = logging.getLogger()
    previous = root.level
    root.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            for doc in gold.documents:
                pseudonymize(doc.text, detect(doc.text))
            # Positive control: the capture really sees what is logged.
            logging.getLogger("control").debug("control-record")
    finally:
        root.setLevel(previous)
    captured = capsys.readouterr()
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "control-record" in logged
    for value in values:
        _no(value, captured.out, captured.err, logged)


def test_exceptions_carry_no_message_and_no_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_text: str) -> list[Span]:
        raise ValueError(CF_VALUE)

    monkeypatch.setattr(cf, "find", boom)
    with pytest.raises(RulesError) as rules_info:
        detect(TEXT)
    with pytest.raises(PseudonymizationError) as pseudo_info:
        pseudonymize("abc", [Span(EntityType.CF, 0, 99, 1.0)])
    with pytest.raises(AnalysisError) as analysis_info:
        analyze(TEXT, [], _Leaky())
    for info in (rules_info, pseudo_info, analysis_info):
        assert str(info.value) == ""
        assert info.value.__cause__ is None
        assert info.value.__suppress_context__ is True


def test_ner_error_carries_no_message() -> None:
    # Imported like main.py does (importlib): torch is not in this environment (R11).
    backend = importlib.import_module("llw_anonymizer.ner.hf_backend")
    with pytest.raises(NerError) as info:
        backend.load(ROOT / "missing-model-dir")
    assert str(info.value) == ""
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ is True


def _modules() -> list[Path]:
    # Plan 006: also the NER package, names, pipeline, settings and the weights lock.
    return (
        sorted((ANON / "rules").glob("*.py"))
        + sorted((ANON / "ner").glob("*.py"))
        + [ANON / name for name in ("pseudonymize.py", "names.py", "pipeline.py", "weights.py")]
    )


def test_rule_modules_never_log_or_print() -> None:
    modules = _modules()
    assert len(modules) >= 22
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name == "logging" for a in node.names):
                pytest.fail(f"import di logging in {path.name}")
            if isinstance(node, ast.ImportFrom) and node.module == "logging":
                pytest.fail(f"import di logging in {path.name}")
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                pytest.fail(f"print in {path.name}")

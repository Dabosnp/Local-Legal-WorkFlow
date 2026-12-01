"""INV-4 / INV-5 with the real model: the whole dev corpus through the pipeline, root logger at
DEBUG, stdout and stderr captured: no gold value appears anywhere (plan 006, step 12)."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from llw_anonymizer.ner import NerBackend
from llw_anonymizer.pipeline import analyze

EVAL = Path(__file__).resolve().parents[3] / "eval" / "anonymization"


def test_dev_corpus_through_the_model_logs_nothing(
    backend: NerBackend,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if str(EVAL) not in sys.path:
        sys.path.insert(0, str(EVAL))
    from llw_eval_anon.gold import load_gold

    gold = load_gold(EVAL / "gold_entities.json")
    values = {e.value for d in gold.documents for e in d.entities if len(e.value) >= 4}
    root = logging.getLogger()
    previous = root.level
    root.setLevel(logging.DEBUG)
    try:
        with caplog.at_level(logging.DEBUG):
            for doc in gold.documents:
                analyze(doc.text, [], backend)
            logging.getLogger("control").debug("control-record")
    finally:
        root.setLevel(previous)
    captured = capsys.readouterr()
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "control-record" in logged
    for value in values:
        if value in captured.out or value in captured.err or value in logged:
            pytest.fail("un valore del gold compare nei log o in stdout/stderr")

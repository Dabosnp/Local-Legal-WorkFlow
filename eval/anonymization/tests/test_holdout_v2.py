"""Holdout v2 (plan 006, step 14, owner decision of 2026-11-14): integrity and wiring only.

The set is the final gate and is never opened by tuning. These tests do not look at the
content: they pin the files, check the line endings and check that the gate uses the full
minimums. Failures use fixed messages.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from llw_eval_anon.baseline import corpus_digest, load_threshold_set
from llw_eval_anon.gold import GoldError, load_gold

EVAL_DIR = Path(__file__).resolve().parents[1]
HOLDOUT_V2 = EVAL_DIR / "holdout_v2_entities.json"
THRESHOLDS = EVAL_DIR / "thresholds.json"
# SHA-256 of the entities file as committed (1fbc4dd).
ENTITIES_SHA256 = "34ad740ddf2b1738cb1cc1193ea85a3869d6a9787e9d98a485a5642fff3d4afd"


def test_entities_file_is_the_committed_one() -> None:
    if hashlib.sha256(HOLDOUT_V2.read_bytes()).hexdigest() != ENTITIES_SHA256:
        pytest.fail("holdout v2 modificato")


def test_corpus_digest_is_pinned() -> None:
    pinned = json.loads(THRESHOLDS.read_text(encoding="utf-8")).get("holdout_v2_digest")
    if not pinned or corpus_digest(HOLDOUT_V2) != pinned:
        pytest.fail("holdout v2 modificato")


def test_loads_as_a_synthetic_set_and_uses_lf_only() -> None:
    try:
        gold = load_gold(HOLDOUT_V2)
    except GoldError:
        pytest.fail("holdout_v2_entities.json non valido")
    assert gold.synthetic is True
    assert all(doc.file.startswith("holdout_v2/") for doc in gold.documents)
    assert len({doc.doc_id for doc in gold.documents}) == len(gold.documents)
    if b"\r" in HOLDOUT_V2.read_bytes():
        pytest.fail("fine riga CRLF in holdout_v2_entities.json")
    for doc in gold.documents:
        if b"\r" in (EVAL_DIR / doc.file).read_bytes():
            pytest.fail(f"fine riga CRLF: {doc.doc_id}")


def test_the_gate_uses_the_full_minimums() -> None:
    thresholds = load_threshold_set(THRESHOLDS).sets["holdout_v2"]
    assert thresholds.precision_floor == 0.85
    assert thresholds.recall_tolerance == 0.0
    floors = thresholds.recall_floor
    for type_ in ("CF", "PIVA", "IBAN"):
        assert floors[type_] == 0.99
    assert floors["PERSONA"] == 0.97
    assert floors["SOCIETA"] == 0.9
    assert floors["INDIRIZZO"] == 0.9
    assert {"PERSONA", "SOCIETA", "INDIRIZZO", "CF", "PIVA", "IBAN"} <= set(thresholds.gated_types)

"""Held-out evaluation set (plan 006, step 2): integrity, size, synthetic data, independence.

Failures use fixed messages: no value or text of the set ever reaches the test output.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest
from llw_eval_anon import vocab
from llw_eval_anon.baseline import corpus_digest
from llw_eval_anon.gold import GoldError, GoldSet, load_gold

EVAL_DIR = Path(__file__).resolve().parents[1]
HOLDOUT = EVAL_DIR / "holdout_entities.json"
DEV = EVAL_DIR / "gold_entities.json"

THRESHOLDS = EVAL_DIR / "thresholds.json"

RULE_TYPES = ("CF", "PIVA", "IBAN", "EMAIL", "TELEFONO", "RG", "TARGA", "DATA_NASCITA")
MODEL_TYPES = ("PERSONA", "SOCIETA", "INDIRIZZO")
MIN_DOCUMENTS = 40
MIN_MODEL = {"PERSONA": 200, "SOCIETA": 80, "INDIRIZZO": 80}
MIN_RULE = 20
MIN_DECOYS = 80
MIN_DECOY_KIND = {"institution": 20, "place": 20}
PERSONA_VARIANTS = {"plain", "title", "inverted", "uppercase", "initials"}
DECOY_KINDS = {
    "amount",
    "case_law",
    "date_non_birth",
    "invoice_number",
    "norm",
    "product_code",
    "prose",
    "protocol_number",
    "sentence_number",
    "institution",
    "place",
}
RESERVED_SUFFIXES = (
    "@example.com",
    ".example.com",
    "@example.net",
    ".example.net",
    "@example.org",
    ".example.org",
    ".example",
    ".test",
    ".invalid",
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")


@pytest.fixture(scope="module")
def holdout() -> GoldSet:
    try:
        return load_gold(HOLDOUT)
    except GoldError:
        pytest.fail("holdout_entities.json non valido")


def test_holdout_loads_and_is_manual_and_synthetic(holdout: GoldSet) -> None:
    raw = json.loads(HOLDOUT.read_text(encoding="utf-8"))
    assert raw["synthetic"] is True
    assert raw["generator"] == "manual"
    assert holdout.synthetic is True
    assert all(doc.file.startswith("holdout/") for doc in holdout.documents)
    assert len({doc.doc_id for doc in holdout.documents}) == len(holdout.documents)


def test_holdout_digest_is_pinned() -> None:
    pinned = json.loads(THRESHOLDS.read_text(encoding="utf-8")).get("holdout_digest")
    if not pinned or corpus_digest(HOLDOUT) != pinned:
        pytest.fail("set tenuto da parte modificato")


def test_files_use_lf_only(holdout: GoldSet) -> None:
    for doc in holdout.documents:
        if b"\r" in (EVAL_DIR / doc.file).read_bytes():
            pytest.fail(f"fine riga CRLF: {doc.doc_id}")
    if b"\r" in HOLDOUT.read_bytes():
        pytest.fail("fine riga CRLF in holdout_entities.json")


def test_minimum_quantities(holdout: GoldSet) -> None:
    assert len(holdout.documents) >= MIN_DOCUMENTS
    types = Counter(e.type for doc in holdout.documents for e in doc.entities)
    for type_, minimum in MIN_MODEL.items():
        assert types[type_] >= minimum, type_
    for type_ in RULE_TYPES:
        assert types[type_] >= MIN_RULE, type_
    decoys = Counter(d.kind for doc in holdout.documents for d in doc.decoys)
    assert sum(decoys.values()) >= MIN_DECOYS
    for kind, minimum in MIN_DECOY_KIND.items():
        assert decoys[kind] >= minimum, kind


def test_variants_and_decoy_kinds_are_known(holdout: GoldSet) -> None:
    for doc in holdout.documents:
        for entity in doc.entities:
            if entity.type == "PERSONA" and entity.variant not in PERSONA_VARIANTS:
                pytest.fail(f"variante PERSONA sconosciuta: {doc.doc_id}")
        for decoy in doc.decoys:
            if decoy.kind not in DECOY_KINDS:
                pytest.fail(f"tipo di decoy sconosciuto: {doc.doc_id}")


def test_decoys_do_not_overlap_entities(holdout: GoldSet) -> None:
    for doc in holdout.documents:
        for decoy in doc.decoys:
            for entity in doc.entities:
                if decoy.start < entity.end and entity.start < decoy.end:
                    pytest.fail(f"decoy sovrapposto a un'entita: {doc.doc_id}")


def test_spans_have_no_outer_whitespace(holdout: GoldSet) -> None:
    for doc in holdout.documents:
        for entity in doc.entities:
            if entity.value != entity.value.strip():
                pytest.fail(f"span con spazi ai bordi: {doc.doc_id}")


def test_emails_use_reserved_domains_only(holdout: GoldSet) -> None:
    for doc in holdout.documents:
        for entity in doc.entities:
            if entity.type == "EMAIL" and not entity.value.casefold().endswith(RESERVED_SUFFIXES):
                pytest.fail(f"email con dominio non riservato: {doc.doc_id}")
        for match in EMAIL_RE.finditer(doc.text):
            if not match.group(0).casefold().endswith(RESERVED_SUFFIXES):
                pytest.fail(f"email con dominio non riservato nel testo: {doc.doc_id}")


def test_no_generator_names(holdout: GoldSet) -> None:
    # Whole vocab entries as word sequences: a particle alone ("De") is not a generator name.
    patterns = [
        re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.IGNORECASE)
        for name in (
            *vocab.MALE_NAMES,
            *vocab.FEMALE_NAMES,
            *vocab.SURNAMES,
            *vocab.PARTICLE_SURNAMES,
            *vocab.ACCENTED_SURNAMES,
            *vocab.ACCENTED_FIRST_NAMES,
        )
    ]
    for doc in holdout.documents:
        for entity in doc.entities:
            if entity.type not in ("PERSONA", "SOCIETA"):
                continue
            if any(pattern.search(entity.value) for pattern in patterns):
                pytest.fail(f"nome o cognome del generatore nel set: {doc.doc_id}")


def test_model_values_absent_from_dev_corpus(holdout: GoldSet) -> None:
    dev_texts = [doc.text for doc in load_gold(DEV).documents]
    for doc in holdout.documents:
        for entity in doc.entities:
            if entity.type not in MODEL_TYPES:
                continue
            pattern = re.compile(r"(?<!\w)" + re.escape(entity.value) + r"(?!\w)")
            if any(pattern.search(text) for text in dev_texts):
                pytest.fail(f"valore del set presente nel corpus dev: {doc.doc_id}")

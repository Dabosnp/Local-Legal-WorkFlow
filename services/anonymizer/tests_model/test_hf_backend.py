"""The real NER backend: offline loading, predictions on synthetic sentences, hash check,
determinism. Failures use fixed messages: no text or value reaches the test output."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from llw_anonymizer.entities import EntityType
from llw_anonymizer.ner import NerBackend, NerError

SENTENCE = (
    "Il sig. Mario Rossi, residente in Via Garibaldi 12, 00100 Roma (RM), socio della "
    "Alfa Costruzioni S.r.l., ha incaricato l'Avv. Giulia Verdi."
)


def _found(backend: NerBackend, text: str) -> set[tuple[str, str]]:
    return {(s.type.value, text[s.start : s.end]) for s in backend.predict(text)}


def test_loading_needs_no_network(backend: NerBackend) -> None:
    # The session fixture loaded the model with every socket connection blocked.
    assert backend is not None
    assert "torch" in sys.modules


def test_persons_companies_and_addresses(backend: NerBackend) -> None:
    found = _found(backend, SENTENCE)
    expected = {
        ("PERSONA", "Mario Rossi"),
        ("PERSONA", "Giulia Verdi"),
        ("SOCIETA", "Alfa Costruzioni S.r.l."),
        ("INDIRIZZO", "Via Garibaldi 12, 00100 Roma (RM)"),
    }
    if not expected <= found:
        pytest.fail("entita attese non trovate dal modello")


def test_only_model_types_are_returned(backend: NerBackend) -> None:
    text = "Nato a Roma il 12/03/1980, tel. 333 1234567, IBAN IT60X0542811101000000123456."
    for span in backend.predict(text):
        assert span.type in (EntityType.PERSONA, EntityType.SOCIETA, EntityType.INDIRIZZO)


def test_long_text_uses_windows_with_valid_offsets(backend: NerBackend) -> None:
    text = (SENTENCE + " ") * 120 + "Firmato: Luca Bianchi 😀"
    spans = backend.predict(text)
    assert all(0 <= s.start < s.end <= len(text) for s in spans)
    assert spans == sorted(spans, key=lambda s: (s.start, s.end))
    if text[-len("Luca Bianchi 😀") : -2] not in {text[s.start : s.end] for s in spans}:
        pytest.fail("persona in fondo al testo lungo non trovata")


def test_predictions_are_deterministic(backend: NerBackend) -> None:
    assert backend.predict(SENTENCE) == backend.predict(SENTENCE)


def test_empty_text(backend: NerBackend) -> None:
    assert backend.predict("") == []
    assert backend.predict("   \n") == []


def _copy_with_links(source: Path, target: Path) -> None:
    target.mkdir()
    for item in source.iterdir():
        try:
            os.link(item, target / item.name)
        except OSError:
            shutil.copyfile(item, target / item.name)


def test_altered_weights_are_refused(model_dir: Path, tmp_path: Path, no_network: None) -> None:
    from llw_anonymizer.ner.hf_backend import load

    copy = tmp_path / "model"
    _copy_with_links(model_dir, copy)
    config = copy / "config.json"
    data = config.read_bytes()
    config.unlink()  # never write through a hard link into the shared cache
    config.write_bytes(data.replace(b'"O"', b'"X"', 1))
    with pytest.raises(NerError) as info:
        load(copy)
    assert str(info.value) == ""
    assert info.value.__cause__ is None


def test_missing_directory_is_refused(tmp_path: Path) -> None:
    from llw_anonymizer.ner.hf_backend import load

    with pytest.raises(NerError):
        load(tmp_path / "missing")

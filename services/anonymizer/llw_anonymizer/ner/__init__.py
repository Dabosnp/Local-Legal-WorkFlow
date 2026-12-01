"""NER backend of the anonymizer (plan 006, ADR 010).

This package never imports ``torch`` nor ``transformers`` at module level: only
``llw_anonymizer.ner.hf_backend`` does, inside ``load``. No logging and no print here (INV-5).
"""

from typing import Protocol

from llw_anonymizer.entities import Span


class NerError(Exception):
    """Failure of the NER backend. Never carries a message or a cause (INV-4, INV-5)."""


class NerBackend(Protocol):
    def predict(self, text: str) -> list[Span]:
        """Spans of PERSONA, SOCIETA and INDIRIZZO found by the model, sorted by position."""
        ...

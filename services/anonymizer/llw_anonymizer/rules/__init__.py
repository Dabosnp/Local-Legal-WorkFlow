"""Deterministic detection rules (TRD 2.2, step 1 of the pipeline)."""

from llw_anonymizer.entities import Span
from llw_anonymizer.rules import cf, iban, overlap, piva


class RulesError(Exception):
    """Internal failure of the rules. Never carries a message or a cause (INV-4, INV-5)."""


def detect(text: str) -> list[Span]:
    """Return the non-overlapping spans found by the rules, sorted by position."""
    try:
        spans: list[Span] = []
        for module in (cf, piva, iban):
            spans.extend(module.find(text))
        return overlap.resolve(spans)
    except Exception:
        raise RulesError() from None

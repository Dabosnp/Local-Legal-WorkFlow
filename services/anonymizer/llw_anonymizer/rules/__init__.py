"""Deterministic detection rules (TRD 2.2, step 1 of the pipeline)."""

from llw_anonymizer.entities import Span


class RulesError(Exception):
    """Internal failure of the rules. Never carries a message or a cause (INV-4, INV-5)."""


def detect(text: str) -> list[Span]:
    """Return the non-overlapping spans found by the rules, sorted by position."""
    return []

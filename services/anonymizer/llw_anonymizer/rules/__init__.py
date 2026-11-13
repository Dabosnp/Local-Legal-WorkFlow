"""Deterministic detection rules (TRD 2.2, step 1 of the pipeline)."""

from llw_anonymizer.entities import Span
from llw_anonymizer.rules import (
    addresses,
    cf,
    companies,
    contact,
    dates,
    iban,
    names,
    overlap,
    piva,
    plates,
    proceedings,
)


class RulesError(Exception):
    """Internal failure of the rules. Never carries a message or a cause (INV-4, INV-5)."""


def detect(text: str) -> list[Span]:
    """Return the non-overlapping spans found by the rules, sorted by position."""
    try:
        spans: list[Span] = []
        for module in (cf, piva, iban):
            spans.extend(module.find(text))
        spans.extend(contact.find_emails(text))
        spans.extend(contact.find_phones(text))
        spans.extend(proceedings.find(text))
        spans.extend(plates.find(text))
        spans.extend(dates.find(text))
        # Support rules for the model types (plan 006, D17).
        spans.extend(names.find(text))
        spans.extend(companies.find(text))
        spans.extend(addresses.find(text))
        return overlap.resolve(spans)
    except Exception:
        raise RulesError() from None

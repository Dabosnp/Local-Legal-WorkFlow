"""Vocabulary of the RAG corpus: reuses the invented names and codes of ``llw_eval_anon``.

Every person, tax code, VAT number and IBAN comes from there (INV-7): no real client data.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ANON = Path(__file__).resolve().parents[2] / "anonymization"
if str(_ANON) not in sys.path:
    sys.path.insert(0, str(_ANON))

from llw_eval_anon import synth_codes
from llw_eval_anon.vocab import (
    ACCENTED_FIRST_NAMES,
    ACCENTED_SURNAMES,
    BANK_NAMES,
    CITIES,
    COMPANY_FORMS,
    COMPANY_PREFIXES,
    COMPANY_SECTORS,
    FEMALE_NAMES,
    FICTITIOUS_ABI,
    MALE_NAMES,
    MONTHS,
    STREETS,
    SURNAMES,
)

__all__ = [
    "ACCENTED_FIRST_NAMES",
    "ACCENTED_SURNAMES",
    "BANK_NAMES",
    "CITIES",
    "COMPANY_FORMS",
    "COMPANY_PREFIXES",
    "COMPANY_SECTORS",
    "FEMALE_NAMES",
    "FICTITIOUS_ABI",
    "MALE_NAMES",
    "MONTHS",
    "STREETS",
    "SURNAMES",
    "synth_codes",
]

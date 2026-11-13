"""Entity types and spans produced by the deterministic rules and by the NER model."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


class EntityType(StrEnum):
    CF = "CF"
    PIVA = "PIVA"
    IBAN = "IBAN"
    RG = "RG"
    TARGA = "TARGA"
    TELEFONO = "TELEFONO"
    EMAIL = "EMAIL"
    DATA_NASCITA = "DATA_NASCITA"
    # Detected by the model (plan 006), not by the rules.
    PERSONA = "PERSONA"
    SOCIETA = "SOCIETA"
    INDIRIZZO = "INDIRIZZO"


@dataclass(frozen=True, slots=True)
class Span:
    """A detected entity. It carries no value: the value is read from the text.

    ``start`` and ``end`` are Python code point indexes (``text[start:end]``), not UTF-16 units
    or bytes: the conversion is the caller's job (plan 005, R8).
    """

    type: EntityType
    start: int
    end: int
    score: float
    # Who found it (plan 006, step 10): the rules (default) or the NER model.
    source: Literal["rule", "model"] = "rule"

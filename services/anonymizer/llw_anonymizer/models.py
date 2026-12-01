"""Contract of POST /analyze (TRD 2.2). Texts and values are excluded from ``repr``."""

import re
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from llw_anonymizer.entities import EntityType

MAX_KNOWN_ENTITIES = 1000
MAX_KNOWN_VALUE = 300
_PSEUDONYM = re.compile(r"\[([A-Z_]+)_([1-9][0-9]{0,8})\]")


class KnownEntity(BaseModel):
    """A value already pseudonymized earlier in the conversation (F-14, plan 006 D9)."""

    type: EntityType
    value: str = Field(repr=False, min_length=1, max_length=MAX_KNOWN_VALUE)
    pseudonym: str = Field(max_length=40)

    @model_validator(mode="after")
    def _pseudonym_matches_type(self) -> Self:
        match = _PSEUDONYM.fullmatch(self.pseudonym)
        if match is None or match.group(1) != self.type.value:
            raise ValueError("pseudonimo non valido")
        return self


class AnalyzeRequest(BaseModel):
    text: str = Field(repr=False, min_length=1)
    conversation_id: str
    known_entities: list[KnownEntity] = Field(default_factory=list, max_length=MAX_KNOWN_ENTITIES)


class DetectedEntity(BaseModel):
    type: str
    start: int
    end: int
    score: float
    source: Literal["rule", "model"]


class MappingEntry(BaseModel):
    pseudonym: str
    type: str
    value: str = Field(repr=False)


class AnalyzeResponse(BaseModel):
    entities: list[DetectedEntity]
    pseudonymized_text: str = Field(repr=False)
    proposed_mapping: list[MappingEntry]


class ErrorResponse(BaseModel):
    """Fixed error body of /analyze: a code, never a value (plan 006, D11)."""

    error: str

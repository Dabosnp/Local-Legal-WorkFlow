"""Contract of POST /analyze (TRD 2.2). Texts and values are excluded from ``repr``."""

from typing import Literal

from pydantic import BaseModel, Field


class KnownEntity(BaseModel):
    type: str
    value: str = Field(repr=False)
    pseudonym: str


class AnalyzeRequest(BaseModel):
    text: str = Field(repr=False, min_length=1)
    conversation_id: str
    known_entities: list[KnownEntity] = []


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
    error: str
    stub: bool

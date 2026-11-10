"""Gold set schema and loader. Values and texts never appear in repr or in error messages."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ENTITY_TYPES: tuple[str, ...] = (
    "CF",
    "PIVA",
    "IBAN",
    "RG",
    "TARGA",
    "TELEFONO",
    "EMAIL",
    "DATA_NASCITA",
    "PERSONA",
    "SOCIETA",
    "INDIRIZZO",
)

SCHEMA_VERSION = 1


class GoldError(Exception):
    """Raised when the gold set is inconsistent. Messages carry only fixed text and IDs."""


@dataclass(frozen=True)
class GoldEntity:
    type: str
    start: int
    end: int
    value: str = field(repr=False)
    variant: str


@dataclass(frozen=True)
class Decoy:
    """A sequence that must NOT be masked."""

    kind: str
    start: int
    end: int


@dataclass(frozen=True)
class GoldDocument:
    doc_id: str
    kind: str
    file: str
    sha256: str
    entities: tuple[GoldEntity, ...]
    decoys: tuple[Decoy, ...]
    text: str = field(repr=False)


@dataclass(frozen=True)
class GoldSet:
    schema_version: int
    generator: str
    seed: int
    synthetic: bool
    documents: tuple[GoldDocument, ...]


def read_corpus_file(path: Path) -> str:
    """Read a corpus file keeping line endings untouched (offsets are string indexes)."""
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_document(doc: GoldDocument) -> None:
    length = len(doc.text)
    previous_end = 0
    for entity in sorted(doc.entities, key=lambda e: (e.start, e.end)):
        if entity.type not in ENTITY_TYPES:
            raise GoldError(f"tipo sconosciuto: {doc.doc_id}")
        if not 0 <= entity.start < entity.end <= length:
            raise GoldError(f"span fuori dal testo: {doc.doc_id}")
        if doc.text[entity.start : entity.end] != entity.value:
            raise GoldError(f"valore non coerente con il testo: {doc.doc_id}")
        if entity.start < previous_end:
            raise GoldError(f"entita sovrapposte: {doc.doc_id}")
        previous_end = entity.end
    for decoy in doc.decoys:
        if not 0 <= decoy.start < decoy.end <= length:
            raise GoldError(f"decoy fuori dal testo: {doc.doc_id}")


def load_gold(path: Path) -> GoldSet:
    """Load and validate a gold set; corpus files are resolved relative to ``path``."""
    with open(path, encoding="utf-8", newline="") as handle:
        raw: dict[str, Any] = json.load(handle)
    if raw.get("synthetic") is not True:
        raise GoldError("il gold set deve essere sintetico")
    documents: list[GoldDocument] = []
    for item in raw["documents"]:
        doc_id = str(item["doc_id"])
        corpus_path = path.parent / item["file"]
        if not corpus_path.is_file() or sha256_file(corpus_path) != item["sha256"]:
            raise GoldError(f"corpus alterato: {doc_id}")
        doc = GoldDocument(
            doc_id=doc_id,
            kind=str(item["kind"]),
            file=str(item["file"]),
            sha256=str(item["sha256"]),
            entities=tuple(
                GoldEntity(
                    type=e["type"],
                    start=int(e["start"]),
                    end=int(e["end"]),
                    value=e["value"],
                    variant=e["variant"],
                )
                for e in item["entities"]
            ),
            decoys=tuple(
                Decoy(kind=d["kind"], start=int(d["start"]), end=int(d["end"]))
                for d in item["decoys"]
            ),
            text=read_corpus_file(corpus_path),
        )
        _check_document(doc)
        documents.append(doc)
    return GoldSet(
        schema_version=int(raw["schema_version"]),
        generator=str(raw["generator"]),
        seed=int(raw["seed"]),
        synthetic=True,
        documents=tuple(documents),
    )

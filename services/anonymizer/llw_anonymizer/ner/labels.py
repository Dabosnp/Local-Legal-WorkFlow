"""BIO labels of the model and their mapping to entity types (from ``model.lock.json``)."""

from __future__ import annotations

from dataclasses import dataclass

from llw_anonymizer.entities import EntityType

MODEL_TYPES = (EntityType.PERSONA, EntityType.SOCIETA, EntityType.INDIRIZZO)


@dataclass(frozen=True)
class LabelMap:
    """Model label (without B-/I-) -> entity type; ``context`` labels only extend an address."""

    types: dict[str, EntityType]
    context: frozenset[str]

    @classmethod
    def from_lock(cls, labels: dict[str, str | None], context: tuple[str, ...]) -> LabelMap:
        types: dict[str, EntityType] = {}
        for label, value in labels.items():
            if value is None:
                continue
            entity = EntityType(value)
            if entity not in MODEL_TYPES:
                raise ValueError("tipo non ammesso per il modello")
            types[label] = entity
        return cls(types=types, context=frozenset(context))


def split_label(label: str) -> tuple[str, str]:
    """``"B-FULLNAME"`` -> ``("B", "FULLNAME")``; ``"O"`` (or anything else) -> ``("O", "")``."""
    if len(label) > 2 and label[1] == "-" and label[0] in "BI":
        return label[0], label[2:]
    return "O", ""

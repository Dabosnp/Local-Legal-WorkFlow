"""Markdown preview of a draft (F-11) and the input it is rendered from."""

from dataclasses import dataclass, field

from llw_core.cloud.store import MappingRow


@dataclass(frozen=True)
class PreviewInput:
    draft_id: str
    messages: list[dict[str, str]] = field(repr=False)
    mapping: list[MappingRow]
    counts: dict[str, int]
    expires_at: float
    manual_added: int = 0
    manual_removed: int = 0

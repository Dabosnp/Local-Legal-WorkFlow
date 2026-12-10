"""Provider of archive passages for the cloud mode (F-49, INV-11).

``studio-cloud-anonimizzato`` has no archive (an empty provider). ``archivio-cloud-anonimizzato``
uses the real one (``archive_context.py``). Whatever a provider returns goes through the
anonymizer in the same call as the question, then through the preview and the approval.
"""

from dataclasses import dataclass, field
from typing import Protocol

from llw_core.auth import UserContext
from llw_core.rag.citations import SourceRef


@dataclass(frozen=True)
class Passage:
    source_id: str
    text: str = field(repr=False)
    # Where the passage comes from: stays local (preview legend and encrypted draft sources),
    # never part of the payload (INV-4).
    source: SourceRef | None = field(default=None, repr=False, compare=False)


class ContextProvider(Protocol):
    async def passages(self, user: UserContext, query: str) -> list[Passage]: ...


class EmptyContextProvider:
    async def passages(self, user: UserContext, query: str) -> list[Passage]:
        return []

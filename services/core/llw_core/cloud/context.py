"""Provider of archive passages for the cloud mode (F-49, INV-11).

Today it is empty: the RAG arrives with phase 6. Whatever a provider returns goes through the
anonymizer in the same call as the question, then through the preview and the approval.
"""

from dataclasses import dataclass, field
from typing import Protocol

from llw_core.auth import UserContext


@dataclass(frozen=True)
class Passage:
    source_id: str
    text: str = field(repr=False)


class ContextProvider(Protocol):
    async def passages(self, user: UserContext, query: str) -> list[Passage]: ...


class EmptyContextProvider:
    async def passages(self, user: UserContext, query: str) -> list[Passage]:
        return []

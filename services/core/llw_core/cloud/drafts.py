"""Draft creation: pseudonymize, build the payload, store it encrypted (INV-1, INV-11).

Nothing here talks to litellm. A draft exists only after the anonymizer answered a valid 200
for the question and for every archive passage in the SAME call.
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from llw_core.auth import UserContext
from llw_core.cloud import payload as payload_mod
from llw_core.cloud.anonymizer_client import AnonymizerClient
from llw_core.cloud.context import ContextProvider
from llw_core.cloud.preview import PreviewInput
from llw_core.cloud.prompt import CLOUD_SYSTEM_PROMPT
from llw_core.cloud.store import NewDraft, Store
from llw_core.errors import CoreError, ErrorCode
from llw_core.settings import Settings

_log = logging.getLogger("llw_core.cloud")
SEPARATOR = "\n\n<<<LLW-SEP>>>\n\n"
CONTEXT_HEADER = "Brani pertinenti dell'archivio dello studio (anonimizzati):\n\n"

Renderer = Callable[[PreviewInput], str]


@dataclass(frozen=True)
class CreatedDraft:
    draft_id: str
    payload_sha256: str
    counts: dict[str, int]
    expires_at: float
    preview_markdown: str = field(repr=False)


class DraftService:
    def __init__(
        self,
        store: Store,
        anonymizer: AnonymizerClient,
        context: ContextProvider,
        settings: Settings,
        render: Renderer,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._anonymizer = anonymizer
        self._context = context
        self._settings = settings
        self._render = render
        self._clock = clock

    async def create(self, user: UserContext, user_text: str) -> CreatedDraft:
        if not user.chat_id:
            raise CoreError(ErrorCode.CHAT_ID_MISSING)
        if not user_text.strip():
            raise CoreError(ErrorCode.INVALID_REQUEST)
        conversation = await self._store.conversation(user.chat_id, user.user_id)
        known = await self._store.mappings(conversation.id)
        history = await self._store.turns(conversation.id)
        passages = await self._context.passages(user, user_text)
        texts = [user_text, *(p.text for p in passages)]
        if any(SEPARATOR in t for t in texts):
            raise CoreError(ErrorCode.ANON_BLOCKED)
        analysis = await self._anonymizer.analyze(SEPARATOR.join(texts), conversation.id, known)
        parts = analysis.text.split(SEPARATOR)
        if len(parts) != len(texts):
            _log.warning("anonymizer_blocked", extra={"outcome": "parts_mismatch"})
            raise CoreError(ErrorCode.ANON_BLOCKED)

        messages: list[dict[str, str]] = [{"role": "system", "content": CLOUD_SYSTEM_PROMPT}]
        if len(parts) > 1:
            messages.append({"role": "system", "content": CONTEXT_HEADER + "\n\n".join(parts[1:])})
        messages.extend({"role": role, "content": text} for role, text in history)
        messages.append({"role": "user", "content": parts[0]})

        settings = self._settings
        payload = payload_mod.build(settings.cloud_model_alias, messages, settings.cloud_max_tokens)
        sha = payload_mod.sha256_hex(payload)
        now = self._clock()
        draft_id = str(uuid.uuid4())
        expires_at = now + settings.draft_ttl_s
        rows = [*known, *(m for m in analysis.mapping)]
        unique = {r.pseudonym: r for r in rows}
        markdown = self._render(
            PreviewInput(
                draft_id=draft_id,
                messages=messages,
                mapping=list(unique.values()),
                counts=analysis.counts,
                expires_at=expires_at,
                payload_sha256=sha,
            )
        )
        await self._store.create_draft(
            NewDraft(
                draft_id=draft_id,
                conversation_id=conversation.id,
                user_id=user.user_id,
                chat_id=user.chat_id,
                payload=payload,
                payload_sha256=sha,
                preview_sha256=payload_mod.sha256_hex(markdown.encode("utf-8")),
                entity_counts=analysis.counts,
                now=now,
                ttl_s=settings.draft_ttl_s,
                new_mappings=tuple(analysis.mapping),
            )
        )
        await self._store.purge_unapproved(now, settings.draft_payload_retention_s)
        _log.info(
            "draft_created",
            extra={
                "user_id": user.user_id,
                "draft_id": draft_id,
                "count": sum(analysis.counts.values()),
                "outcome": "ok",
            },
        )
        return CreatedDraft(draft_id, sha, analysis.counts, expires_at, markdown)

"""Draft creation: pseudonymize, build the payload, store it encrypted (INV-1, INV-11).

Nothing here talks to litellm. A draft exists only after the anonymizer answered a valid 200
for the question and for every archive passage in the SAME call.
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from llw_core.auth import UserContext
from llw_core.cloud import payload as payload_mod
from llw_core.cloud.anonymizer_client import AnonymizerClient
from llw_core.cloud.archive_context import (
    ArchiveContext,
    legend_lines,
    practice_from_json,
    sources_from_json,
    sources_to_json,
)
from llw_core.cloud.context import ContextProvider
from llw_core.cloud.masking import AddItem, MaskingError, apply_masking
from llw_core.cloud.preview import PreviewInput
from llw_core.cloud.prompt import CLOUD_ARCHIVE_SYSTEM_PROMPT, CLOUD_SYSTEM_PROMPT
from llw_core.cloud.store import Draft, NewDraft, Store
from llw_core.errors import CoreError, ErrorCode
from llw_core.rag.citations import contains_marker, neutralize_markers
from llw_core.settings import Settings

_log = logging.getLogger("llw_core.cloud")
# Longest question accepted in archive mode: scanned and anonymized as it is, so it stays well
# under the 60,000 characters of the anonymizer (which also holds the passages).
ARCHIVE_QUESTION_MAX_CHARS = 20_000
SEPARATOR = "\n\n<<<LLW-SEP>>>\n\n"
CONTEXT_HEADER = "Brani pertinenti dell'archivio dello studio (anonimizzati):\n\n"
# A passage or a question that already contains a citation marker (any form of the one grammar of
# `rag/citations.py`) could pass for one of ours: blocked.

Renderer = Callable[[PreviewInput], str]


@dataclass(frozen=True)
class DraftView:
    draft_id: str
    state: str
    expires_at: float
    payload_sha256: str
    entity_counts: dict[str, int]
    preview_markdown: str = field(repr=False)
    pseudonymized_messages: list[dict[str, str]] = field(repr=False)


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

    async def create(
        self, user: UserContext, user_text: str, archive: ArchiveContext | None = None
    ) -> CreatedDraft:
        """Build a draft; ``archive`` is set only by `archivio-cloud-anonimizzato` (D10)."""
        if not user.chat_id:
            raise CoreError(ErrorCode.CHAT_ID_MISSING)
        if not user_text.strip():
            raise CoreError(ErrorCode.INVALID_REQUEST)
        conversation = await self._store.conversation(user.chat_id, user.user_id)
        known = await self._store.mappings(conversation.id)
        history = await self._store.turns(conversation.id)
        if archive is not None:
            passages = archive.passages
        else:
            passages = await self._context.passages(user, user_text)
        if archive is not None:
            if len(user_text) > ARCHIVE_QUESTION_MAX_CHARS:
                raise CoreError(ErrorCode.ANON_TEXT_TOO_LARGE)
            # Citation-like markers in the question or in a passage could pass for ours: their
            # brackets become parentheses BEFORE the anonymizer, like in the local chat. The
            # anonymizer still sees everything (INV-1, INV-11); the labels `[Sn]` are added
            # after it.
            user_text = neutralize_markers(user_text)
            passages = [replace(p, text=neutralize_markers(p.text)) for p in passages]
        texts = [user_text, *(p.text for p in passages)]
        if any(SEPARATOR in t for t in texts):
            raise CoreError(ErrorCode.ANON_BLOCKED)
        if archive is not None and any(contains_marker(t) for t in texts):
            raise CoreError(ErrorCode.ANON_BLOCKED)  # fail closed if the neutralization missed
        analysis = await self._anonymizer.analyze(SEPARATOR.join(texts), conversation.id, known)
        parts = analysis.text.split(SEPARATOR)
        if len(parts) != len(texts):
            _log.warning("anonymizer_blocked", extra={"outcome": "parts_mismatch"})
            raise CoreError(ErrorCode.ANON_BLOCKED)

        system_prompt = CLOUD_ARCHIVE_SYSTEM_PROMPT if archive is not None else CLOUD_SYSTEM_PROMPT
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if len(parts) > 1:
            if archive is not None:
                # Labels are added after the anonymizer: it never sees them (R10), and only the
                # label and the pseudonymized text reach the payload, never the source (INV-4).
                body = "\n\n".join(
                    f"[{p.source_id}]\n{part}" for p, part in zip(passages, parts[1:], strict=True)
                )
            else:
                body = "\n\n".join(parts[1:])
            messages.append({"role": "system", "content": CONTEXT_HEADER + body})
        messages.extend({"role": role, "content": text} for role, text in history)
        messages.append({"role": "user", "content": parts[0]})

        settings = self._settings
        payload = payload_mod.build(settings.cloud_model_alias, messages, settings.cloud_max_tokens)
        sha = payload_mod.sha256_hex(payload)
        now = self._clock()
        draft_id = str(uuid.uuid4())
        expires_at = now + settings.draft_ttl_s
        sources_json = (
            sources_to_json(
                [p.source for p in passages if p.source is not None], archive.practice_header
            )
            if archive is not None
            else ""
        )
        legend = tuple(legend_lines(sources_from_json(sources_json)))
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
                sources_legend=legend,
                practice_header=practice_from_json(sources_json),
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
                sources_json=sources_json,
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

    # access and views ----------------------------------------------------------------

    async def load(
        self, draft_id: str, user: UserContext, *, same_chat: bool = True, strict: bool = True
    ) -> Draft:
        """Fetch a draft for its author. Order: 404, 403, already used 409, expired 410."""
        draft = await self._store.draft(draft_id)
        if draft is None:
            raise CoreError(ErrorCode.DRAFT_NOT_FOUND)
        if draft.user_id != user.user_id or (same_chat and draft.chat_id != user.chat_id):
            raise CoreError(ErrorCode.DRAFT_FORBIDDEN)
        if not strict:
            return draft
        if draft.state in ("approved", "sent", "failed"):
            raise CoreError(ErrorCode.DRAFT_ALREADY_USED)
        if draft.state == "expired" or draft.expires_at <= self._clock():
            raise CoreError(ErrorCode.DRAFT_EXPIRED)
        return draft

    async def current(self, user: UserContext) -> Draft:
        if not user.chat_id:
            raise CoreError(ErrorCode.CHAT_ID_MISSING)
        now = self._clock()
        draft = await self._store.current_pending(user.user_id, user.chat_id, now)
        if draft is not None:
            return draft
        # No pending draft: say why, from the newest draft of this chat (the Action only
        # knows /current, so a second "approve" must read "already used", not "not found").
        latest = await self._store.latest_state(user.user_id, user.chat_id)
        if latest is None:
            raise CoreError(ErrorCode.DRAFT_NOT_FOUND)
        state, expires_at = latest
        if state in ("approved", "sent", "failed"):
            raise CoreError(ErrorCode.DRAFT_ALREADY_USED)
        if state == "expired" or expires_at <= now:
            raise CoreError(ErrorCode.DRAFT_EXPIRED)
        raise CoreError(ErrorCode.DRAFT_NOT_FOUND)

    async def view(self, draft: Draft) -> DraftView:
        if not draft.payload:
            raise CoreError(ErrorCode.DRAFT_EXPIRED)
        messages = payload_mod.messages_of(draft.payload)
        mapping = await self._store.mappings(draft.conversation_id)
        markdown = self._render(
            PreviewInput(
                draft_id=draft.id,
                messages=messages,
                mapping=mapping,
                counts=draft.entity_counts,
                expires_at=draft.expires_at,
                payload_sha256=draft.payload_sha256,
                manual_added=draft.manual_added,
                manual_removed=draft.manual_removed,
                include_legend=self._settings.preview_legend,
                sources_legend=tuple(legend_lines(sources_from_json(draft.sources_json))),
                practice_header=practice_from_json(draft.sources_json),
            )
        )
        return DraftView(
            draft.id,
            draft.state,
            draft.expires_at,
            draft.payload_sha256,
            draft.entity_counts,
            markdown,
            messages,
        )

    async def patch(
        self,
        user: UserContext,
        draft_id: str,
        expected_sha256: str,
        add: list[AddItem],
        remove: list[str],
    ) -> DraftView:
        draft = await self.load(draft_id, user)
        if draft.payload_sha256 != expected_sha256:
            raise CoreError(ErrorCode.DRAFT_CHANGED)
        mapping = await self._store.mappings(draft.conversation_id)
        try:
            result = apply_masking(
                payload_mod.messages_of(draft.payload),
                mapping,
                list(draft.unmasked),
                add,
                remove,
            )
        except MaskingError:
            raise CoreError(ErrorCode.INVALID_REQUEST) from None
        payload = payload_mod.with_messages(draft.payload, result.messages)
        sha = payload_mod.sha256_hex(payload)
        all_rows = {r.pseudonym: r for r in [*mapping, *result.new_mappings]}
        markdown = self._render(
            PreviewInput(
                draft_id=draft.id,
                messages=result.messages,
                mapping=list(all_rows.values()),
                counts=result.counts,
                expires_at=draft.expires_at,
                payload_sha256=sha,
                manual_added=draft.manual_added + result.added,
                manual_removed=draft.manual_removed + result.removed,
                include_legend=self._settings.preview_legend,
                sources_legend=tuple(legend_lines(sources_from_json(draft.sources_json))),
                practice_header=practice_from_json(draft.sources_json),
            )
        )
        ok = await self._store.update_draft(
            draft.id,
            expected_sha256=expected_sha256,
            payload=payload,
            payload_sha256=sha,
            preview_sha256=payload_mod.sha256_hex(markdown.encode("utf-8")),
            entity_counts=result.counts,
            manual_added=draft.manual_added + result.added,
            manual_removed=draft.manual_removed + result.removed,
            unmasked=tuple(result.unmasked),
            new_mappings=tuple(result.new_mappings),
            conversation_id=draft.conversation_id,
            now=self._clock(),
        )
        if not ok:
            raise CoreError(ErrorCode.DRAFT_CHANGED)
        _log.info(
            "draft_patched",
            extra={
                "user_id": user.user_id,
                "draft_id": draft.id,
                "count": result.added + result.removed,
                "outcome": "ok",
            },
        )
        updated = await self._store.draft(draft.id)
        if updated is None:
            raise CoreError(ErrorCode.INTERNAL_ERROR)
        return await self.view(updated)

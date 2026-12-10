"""Approval and sending: the ONLY path to litellm (INV-1, INV-11, ADR 011).

Order of checks, each failing with zero calls to litellm: draft exists (404), author in the
same chat (403), state pending (409), not expired (410), hash equal to the stored one (409),
hash recomputed on the decrypted bytes (409), anti-leak check on the bytes, then ONE
transaction that moves `pending -> approved` and appends the `send` audit record
(write-ahead). Only after the commit the gateway is called. Logs: ids, outcomes, durations.
"""

import asyncio
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from llw_core.audit.chain import AuditLog, AuditRecord, AuditWriteError
from llw_core.auth import UserContext
from llw_core.cloud import payload as payload_mod
from llw_core.cloud.anonymizer_client import check_no_leftover
from llw_core.cloud.archive_context import legend_lines, practice_from_json, sources_from_json
from llw_core.cloud.display import render_approved
from llw_core.cloud.drafts import DraftService
from llw_core.cloud.litellm_client import CloudSendError, LiteLLMClient
from llw_core.cloud.masking import repseudonymize
from llw_core.cloud.reidentify import reidentify
from llw_core.cloud.store import Draft, MappingRow, Store
from llw_core.errors import CoreError, ErrorCode
from llw_core.rag.citations import CitationFilter, strip_labels
from llw_core.settings import Settings

_log = logging.getLogger("llw_core.cloud")


@dataclass(frozen=True)
class ApprovalResult:
    content: str = field(repr=False)
    warnings: list[str] = field(repr=False)
    audit_seq: int
    # Whole message for the chat (plan 010, D12), built after the answer: "" if it could not be.
    display_markdown: str = field(default="", repr=False)


class Approver:
    def __init__(
        self,
        store: Store,
        audit: AuditLog,
        drafts: DraftService,
        litellm: LiteLLMClient,
        settings: Settings,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store = store
        self._audit = audit
        self._drafts = drafts
        self._litellm = litellm
        self._settings = settings
        self._clock = clock

    def _record(
        self, draft: Draft, user: UserContext, event: str, outcome: str, **kw: Any
    ) -> AuditRecord:
        return AuditRecord(
            event=event,
            user_id=user.user_id,
            user_name=user.name or "",
            chat_id=draft.chat_id,
            draft_id=draft.id,
            provider=self._settings.cloud_provider,
            model=self._settings.cloud_model,
            payload_sha256=draft.payload_sha256,
            entity_counts=draft.entity_counts,
            manual_added=draft.manual_added,
            manual_removed=draft.manual_removed,
            outcome=outcome,
            **kw,
        )

    async def approve(self, user: UserContext, draft_id: str, draft_sha256: str) -> ApprovalResult:
        started = time.perf_counter()
        draft = await self._drafts.load(draft_id, user)
        if draft_sha256 != draft.payload_sha256:
            raise CoreError(ErrorCode.DRAFT_CHANGED)
        if payload_mod.sha256_hex(draft.payload) != draft.payload_sha256:
            raise CoreError(ErrorCode.DRAFT_CHANGED)
        mapping = await self._store.mappings(draft.conversation_id)
        text = "\n".join(m["content"] for m in payload_mod.messages_of(draft.payload))
        allowed = {v.casefold() for v in draft.unmasked}
        if not check_no_leftover(
            text, [m.value for m in mapping if m.value.casefold() not in allowed]
        ):
            _log.warning(
                "approve_blocked", extra={"draft_id": draft.id, "outcome": "value_in_payload"}
            )
            raise CoreError(ErrorCode.ANON_BLOCKED)

        now = self._clock()
        send_record = self._record(
            draft, user, "send", "pending", sent_text=draft.payload.decode("utf-8")
        )

        def approve_and_log(conn: sqlite3.Connection) -> int | None:
            if not self._store.mark_approved(conn, draft.id, draft.payload_sha256, now):
                return None
            return self._audit.append(conn, send_record, ts=now)

        try:
            seq = await self._store.db.transaction(approve_and_log)
        except AuditWriteError:
            _log.error("approve_blocked", extra={"draft_id": draft.id, "outcome": "audit_failed"})
            raise CoreError(ErrorCode.AUDIT_UNAVAILABLE) from None
        if seq is None:
            raise CoreError(ErrorCode.DRAFT_ALREADY_USED)

        # Past this line the text may leave the studio: the audit record already exists.
        try:
            try:
                result = await self._litellm.send(draft.payload)
            except CloudSendError as exc:
                await self._finish(draft, user, "failed", exc.outcome, error_type=exc.code.value)
                self._log_send(draft, user, exc.outcome, started)
                raise CoreError(exc.code) from None
            reid = reidentify(result.content, mapping)
            messages = payload_mod.messages_of(draft.payload)
            # The user turn is kept pseudonymized, also for values unmasked in this draft: a
            # later draft must not carry a value consented to only here (INV-1).
            user_turn = repseudonymize(messages[-1]["content"], mapping, list(draft.unmasked))
            # Same for the assistant turn: the cloud may repeat a value unmasked in this draft.
            assistant_turn = repseudonymize(result.content, mapping, list(draft.unmasked))
            # Archive drafts (plan 009, D11): citations are resolved here, locally, against the
            # sources saved with the draft. The stored turn keeps no `[Sn]`: the next question
            # has its own passages and the same labels would point elsewhere.
            # An archive draft is recognised by its saved snapshot (sources_enc not NULL) and is
            # always filtered, even when the snapshot is empty or unreadable: then nothing passes.
            sources = sources_from_json(draft.sources_json)
            shown = reid.text
            if draft.sources_json != "":
                verified = CitationFilter(sources)
                shown = verified.feed(reid.text) + verified.finish()
                assistant_turn = strip_labels(assistant_turn)
            turns = [("user", user_turn), ("assistant", assistant_turn)]
        except CoreError:
            raise
        except BaseException as exc:
            # The text may already have left: record an uncertain outcome, never a silent 500.
            # Cancellation is not swallowed: the record is written under shield, then re-raised.
            await asyncio.shield(
                self._finish(draft, user, "failed", "uncertain", error_type="internal")
            )
            self._log_send(draft, user, "uncertain", started)
            if isinstance(exc, asyncio.CancelledError):
                raise
            if not isinstance(exc, Exception):
                raise
            raise CoreError(ErrorCode.CLOUD_UNCERTAIN) from None
        warnings = list(reid.warnings)
        result_seq = await self._finish(
            draft,
            user,
            "sent",
            "ok",
            turns=turns,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            cost_usd=result.cost_usd,
        )
        if result_seq is None:
            warnings.append(
                "Il registro degli invii non è stato aggiornato con l'esito: avvisare "
                "l'amministratore."
            )
            result_seq = seq
        self._log_send(
            draft,
            user,
            "ok",
            started,
            audit_seq=result_seq,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            cost_usd=result.cost_usd,
        )
        display = self._display(draft, shown, warnings, mapping, result_seq)
        return ApprovalResult(shown, warnings, result_seq, display)

    def _display(
        self, draft: Draft, shown: str, warnings: list[str], mapping: list[MappingRow], seq: int
    ) -> str:
        """The text has already left: a failure here must not turn into an error (plan 010)."""
        try:
            return render_approved(
                practice_header=practice_from_json(draft.sources_json),
                answer=shown,
                warnings=warnings,
                messages=payload_mod.messages_of(draft.payload),
                sources_legend=legend_lines(sources_from_json(draft.sources_json)),
                mapping=mapping,
                include_legend=self._settings.preview_legend,
                draft_id=draft.id,
                payload_sha256=draft.payload_sha256,
                audit_seq=seq,
            )
        except Exception:
            _log.warning("display_failed", extra={"draft_id": draft.id})
            return ""

    async def _finish(
        self,
        draft: Draft,
        user: UserContext,
        state: str,
        outcome: str,
        *,
        error_type: str = "",
        turns: list[tuple[str, str]] | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> int | None:
        record = self._record(
            draft,
            user,
            "result",
            outcome,
            error_type=error_type,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
        )
        now = self._clock()

        def work(conn: sqlite3.Connection) -> int:
            seq = self._audit.append(conn, record, ts=now)
            conn.execute("UPDATE drafts SET state=? WHERE id=?", (state, draft.id))
            if turns:
                self._store.add_turns_tx(conn, draft.conversation_id, turns, now)
            return seq

        try:
            return await self._store.db.transaction(work)
        except AuditWriteError:
            _log.error("audit_result_failed", extra={"draft_id": draft.id})
            await self._store.set_state(draft.id, state)
            return None

    @staticmethod
    def _log_send(
        draft: Draft,
        user: UserContext,
        outcome: str,
        started: float,
        *,
        audit_seq: int | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        _log.info(
            "cloud_send",
            extra={
                "user_id": user.user_id,
                "draft_id": draft.id,
                "outcome": outcome,
                "audit_seq": audit_seq,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "cost_usd": cost_usd,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )


def make_approver(
    store: Store,
    audit: AuditLog,
    drafts: DraftService,
    client: httpx.AsyncClient,
    settings: Settings,
) -> tuple[Approver, Callable[[], Awaitable[None]]]:
    """Build the approver with its gateway client; the only place LiteLLMClient is created."""
    gateway = LiteLLMClient(
        client, settings.litellm_url, settings.litellm_master_key.get_secret_value()
    )
    return Approver(store, audit, drafts, gateway, settings), gateway.aclose

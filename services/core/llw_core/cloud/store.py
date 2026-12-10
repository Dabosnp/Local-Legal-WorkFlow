"""Repository for conversations, the mapping table, drafts and cloud turns (ADR 003, 011).

Every sensitive value is encrypted with AAD `table.column:<row id>` before it reaches SQLite.
Records hide their sensitive fields from `repr`. A blob that fails to decrypt becomes a
generic service error: the value is never produced.
"""

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from llw_core.errors import CoreError, ErrorCode
from storage.db import Database
from storage.field_cipher import DecryptionError, FieldCipher


@dataclass(frozen=True)
class Conversation:
    id: str
    chat_id: str
    user_id: str


@dataclass(frozen=True)
class MappingRow:
    pseudonym: str
    type: str
    value: str = field(repr=False)


@dataclass(frozen=True)
class Draft:
    id: str
    conversation_id: str
    user_id: str
    chat_id: str
    state: str
    payload_sha256: str
    preview_sha256: str
    entity_counts: dict[str, int]
    manual_added: int
    manual_removed: int
    created_at: float
    expires_at: float
    approved_at: float | None
    payload: bytes = field(repr=False)
    unmasked: tuple[str, ...] = field(repr=False)
    # Snapshot of the archive sources taken when the draft was created (JSON, plan 009, D11):
    # label -> file, page or section. Empty for drafts without archive passages.
    sources_json: str = field(repr=False, default="")


@dataclass(frozen=True)
class NewDraft:
    draft_id: str
    conversation_id: str
    user_id: str
    chat_id: str
    payload: bytes = field(repr=False)
    payload_sha256: str
    preview_sha256: str
    entity_counts: dict[str, int]
    now: float
    ttl_s: float
    new_mappings: tuple[MappingRow, ...] = ()
    sources_json: str = field(repr=False, default="")


def _aad(table: str, column: str, row_id: str) -> str:
    return f"{table}.{column}:{row_id}"


class Store:
    def __init__(self, db: Database, cipher: FieldCipher) -> None:
        self.db = db
        self._cipher = cipher

    def _enc(self, text: str, table: str, column: str, row_id: str) -> bytes:
        return self._cipher.encrypt(text, aad=_aad(table, column, row_id))

    def _dec(self, blob: bytes, table: str, column: str, row_id: str) -> str:
        try:
            return self._cipher.decrypt(blob, aad=_aad(table, column, row_id))
        except DecryptionError:
            raise CoreError(ErrorCode.INTERNAL_ERROR) from None

    # conversations -------------------------------------------------------------------

    async def conversation(self, chat_id: str, user_id: str) -> Conversation:
        def work(conn: sqlite3.Connection) -> Conversation:
            row = conn.execute(
                "SELECT id, user_id FROM conversations WHERE chat_id=?", (chat_id,)
            ).fetchone()
            if row is not None:
                if row[1] != user_id:
                    raise CoreError(ErrorCode.CONVERSATION_FORBIDDEN)
                return Conversation(row[0], chat_id, user_id)
            new_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO conversations VALUES (?,?,?,?)",
                (new_id, chat_id, user_id, time.time()),
            )
            return Conversation(new_id, chat_id, user_id)

        return await self.db.transaction(work)

    # mapping table -------------------------------------------------------------------

    def _read_mappings(self, conn: sqlite3.Connection, conversation_id: str) -> list[MappingRow]:
        rows = conn.execute(
            "SELECT id, pseudonym, type, value_enc FROM mappings WHERE conversation_id=? "
            "ORDER BY created_at, rowid",
            (conversation_id,),
        ).fetchall()
        return [MappingRow(r[1], r[2], self._dec(r[3], "mappings", "value", r[0])) for r in rows]

    def _insert_mappings(
        self,
        conn: sqlite3.Connection,
        conversation_id: str,
        rows: tuple[MappingRow, ...],
        now: float,
    ) -> None:
        existing = {m.pseudonym: m.value for m in self._read_mappings(conn, conversation_id)}
        for row in rows:
            if row.pseudonym in existing:
                if existing[row.pseudonym] != row.value:
                    raise CoreError(ErrorCode.INTERNAL_ERROR)
                continue
            row_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO mappings VALUES (?,?,?,?,?,?)",
                (
                    row_id,
                    conversation_id,
                    row.pseudonym,
                    row.type,
                    self._enc(row.value, "mappings", "value", row_id),
                    now,
                ),
            )
            existing[row.pseudonym] = row.value

    async def mappings(self, conversation_id: str) -> list[MappingRow]:
        return await self.db.run(lambda c: self._read_mappings(c, conversation_id))

    async def add_mappings(self, conversation_id: str, rows: list[MappingRow]) -> None:
        await self.db.transaction(
            lambda c: self._insert_mappings(c, conversation_id, tuple(rows), 0.0)
        )

    # drafts --------------------------------------------------------------------------

    def _row_to_draft(self, row: tuple[Any, ...]) -> Draft:
        (
            did,
            conv,
            user,
            chat,
            state,
            payload_enc,
            psha,
            prsha,
            counts,
            added,
            removed,
            unmasked_enc,
            created,
            expires,
            approved,
            sources_enc,
        ) = row
        payload = (
            self._dec(bytes(payload_enc), "drafts", "payload", str(did)).encode("utf-8")
            if payload_enc is not None
            else b""
        )
        unmasked: tuple[str, ...] = ()
        if unmasked_enc is not None:
            raw = self._dec(bytes(unmasked_enc), "drafts", "unmasked", str(did))
            unmasked = tuple(json.loads(raw))
        sources_json = (
            self._dec(bytes(sources_enc), "drafts", "sources_enc", str(did))
            if sources_enc is not None
            else ""
        )
        return Draft(
            id=str(did),
            conversation_id=str(conv),
            user_id=str(user),
            chat_id=str(chat),
            state=str(state),
            payload_sha256=str(psha),
            preview_sha256=str(prsha),
            entity_counts=json.loads(str(counts)),
            manual_added=int(added),
            manual_removed=int(removed),
            created_at=float(created),
            expires_at=float(expires),
            approved_at=None if approved is None else float(approved),
            payload=payload,
            unmasked=unmasked,
            sources_json=sources_json,
        )

    _DRAFT_COLUMNS = (
        "id, conversation_id, user_id, chat_id, state, payload_enc, payload_sha256, "
        "preview_sha256, entity_counts, manual_added, manual_removed, unmasked_enc, "
        "created_at, expires_at, approved_at, sources_enc"
    )

    async def create_draft(self, new: NewDraft) -> str:
        draft_id = new.draft_id

        def work(conn: sqlite3.Connection) -> str:
            self._insert_mappings(conn, new.conversation_id, new.new_mappings, new.now)
            # Only the newest draft of a conversation can be approved.
            conn.execute(
                "UPDATE drafts SET state='expired' WHERE conversation_id=? AND state='pending'",
                (new.conversation_id,),
            )
            conn.execute(
                "INSERT INTO drafts (id, conversation_id, user_id, chat_id, state, payload_enc, "
                "payload_sha256, preview_sha256, entity_counts, manual_added, manual_removed, "
                "unmasked_enc, created_at, expires_at, approved_at, sources_enc) "
                "VALUES (?,?,?,?,'pending',?,?,?,?,0,0,NULL,?,?,NULL,?)",
                (
                    draft_id,
                    new.conversation_id,
                    new.user_id,
                    new.chat_id,
                    self._enc(new.payload.decode("utf-8"), "drafts", "payload", draft_id),
                    new.payload_sha256,
                    new.preview_sha256,
                    json.dumps(new.entity_counts, sort_keys=True),
                    new.now,
                    new.now + new.ttl_s,
                    self._enc(new.sources_json, "drafts", "sources_enc", draft_id)
                    if new.sources_json
                    else None,
                ),
            )
            return draft_id

        return await self.db.transaction(work)

    async def draft(self, draft_id: str) -> Draft | None:
        def work(conn: sqlite3.Connection) -> Draft | None:
            row = conn.execute(
                f"SELECT {self._DRAFT_COLUMNS} FROM drafts WHERE id=?", (draft_id,)
            ).fetchone()
            return None if row is None else self._row_to_draft(row)

        return await self.db.run(work)

    async def current_pending(self, user_id: str, chat_id: str, now: float) -> Draft | None:
        def work(conn: sqlite3.Connection) -> Draft | None:
            row = conn.execute(
                f"SELECT {self._DRAFT_COLUMNS} FROM drafts WHERE user_id=? AND chat_id=? "
                "AND state='pending' AND expires_at>? ORDER BY created_at DESC, rowid DESC "
                "LIMIT 1",
                (user_id, chat_id, now),
            ).fetchone()
            return None if row is None else self._row_to_draft(row)

        return await self.db.run(work)

    async def latest_state(self, user_id: str, chat_id: str) -> tuple[str, float] | None:
        """State and expiry of the newest draft of a user in a chat; nothing is decrypted."""

        def work(conn: sqlite3.Connection) -> tuple[str, float] | None:
            row = conn.execute(
                "SELECT state, expires_at FROM drafts WHERE user_id=? AND chat_id=? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (user_id, chat_id),
            ).fetchone()
            return None if row is None else (str(row[0]), float(row[1]))

        return await self.db.run(work)

    async def update_draft(
        self,
        draft_id: str,
        *,
        expected_sha256: str,
        payload: bytes,
        payload_sha256: str,
        preview_sha256: str,
        entity_counts: dict[str, int],
        manual_added: int,
        manual_removed: int,
        unmasked: tuple[str, ...],
        new_mappings: tuple[MappingRow, ...],
        conversation_id: str,
        now: float,
    ) -> bool:
        def work(conn: sqlite3.Connection) -> bool:
            self._insert_mappings(conn, conversation_id, new_mappings, now)
            cur = conn.execute(
                "UPDATE drafts SET payload_enc=?, payload_sha256=?, preview_sha256=?, "
                "entity_counts=?, manual_added=?, manual_removed=?, unmasked_enc=? "
                "WHERE id=? AND state='pending' AND payload_sha256=? AND expires_at>?",
                (
                    self._enc(payload.decode("utf-8"), "drafts", "payload", draft_id),
                    payload_sha256,
                    preview_sha256,
                    json.dumps(entity_counts, sort_keys=True),
                    manual_added,
                    manual_removed,
                    self._enc(json.dumps(list(unmasked)), "drafts", "unmasked", draft_id),
                    draft_id,
                    expected_sha256,
                    now,
                ),
            )
            return cur.rowcount == 1

        return await self.db.transaction(work)

    def mark_approved(
        self, conn: sqlite3.Connection, draft_id: str, payload_sha256: str, now: float
    ) -> bool:
        """pending -> approved, atomic. Must run inside a transaction (see approve)."""
        cur = conn.execute(
            "UPDATE drafts SET state='approved', approved_at=? "
            "WHERE id=? AND state='pending' AND payload_sha256=? AND expires_at>?",
            (now, draft_id, payload_sha256, now),
        )
        return cur.rowcount == 1

    async def set_state(self, draft_id: str, state: str) -> None:
        await self.db.run(
            lambda c: c.execute("UPDATE drafts SET state=? WHERE id=?", (state, draft_id))
        )

    async def purge_unapproved(self, now: float, retention_s: float) -> None:
        """D11: drop the payload of drafts never approved after the retention period."""
        await self.db.run(
            lambda c: c.execute(
                "UPDATE drafts SET payload_enc=NULL, unmasked_enc=NULL, sources_enc=NULL, "
                "state='expired' "
                "WHERE state IN ('pending','expired') AND created_at<? "
                "AND payload_enc IS NOT NULL",
                (now - retention_s,),
            )
        )

    # turns ---------------------------------------------------------------------------

    def add_turns_tx(
        self,
        conn: sqlite3.Connection,
        conversation_id: str,
        turns: list[tuple[str, str]],
        now: float,
    ) -> None:
        last = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM turns WHERE conversation_id=?", (conversation_id,)
        ).fetchone()[0]
        for offset, (role, text) in enumerate(turns, start=1):
            row_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO turns VALUES (?,?,?,?,?,?)",
                (
                    row_id,
                    conversation_id,
                    last + offset,
                    role,
                    self._enc(text, "turns", "content", row_id),
                    now,
                ),
            )

    async def add_turns(
        self, conversation_id: str, turns: list[tuple[str, str]], now: float
    ) -> None:
        await self.db.transaction(lambda c: self.add_turns_tx(c, conversation_id, turns, now))

    async def turns(self, conversation_id: str) -> list[tuple[str, str]]:
        def work(conn: sqlite3.Connection) -> list[tuple[str, str]]:
            rows = conn.execute(
                "SELECT id, role, content_enc FROM turns WHERE conversation_id=? ORDER BY seq",
                (conversation_id,),
            ).fetchall()
            return [(r[1], self._dec(r[2], "turns", "content", r[0])) for r in rows]

        return await self.db.run(work)

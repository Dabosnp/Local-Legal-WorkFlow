"""Append-only audit log with an HMAC chain (plan 007, ADR 011, D9).

Each row carries `mac = HMAC-SHA256(k_audit, prev_mac || canonical(record))`, where
`k_audit` is derived with HKDF from `audit_db_key` (`llw/audit-chain/v1`) and `canonical` is
the sorted JSON of the clear fields plus the SHA-256 of the encrypted blobs (verification
needs no decryption). Triggers in the schema block UPDATE and DELETE. Truncating the tail of
the log is not detectable by the chain alone (documented in ADR 011).
"""

import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from storage.field_cipher import DecryptionError, FieldCipher

CHAIN_INFO = b"llw/audit-chain/v1"
GENESIS = "0" * 64


class AuditWriteError(Exception):
    """The audit record could not be written. Carries no content."""

    def __init__(self) -> None:
        super().__init__("audit write failed")


UNREADABLE = "[non decifrabile]"


class AuditReadError(Exception):
    def __init__(self) -> None:
        super().__init__("audit read failed")


@dataclass(frozen=True)
class AuditRecord:
    event: str
    user_id: str
    chat_id: str
    draft_id: str
    provider: str
    model: str
    payload_sha256: str
    entity_counts: dict[str, int]
    manual_added: int
    manual_removed: int
    outcome: str
    user_name: str = field(default="", repr=False)
    sent_text: str | None = field(default=None, repr=False)
    error_type: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


@dataclass(frozen=True)
class AuditRow:
    seq: int
    ts: float
    record: AuditRecord

    @property
    def sent_text(self) -> str | None:
        return self.record.sent_text

    @property
    def user_name(self) -> str:
        return self.record.user_name


@dataclass(frozen=True)
class VerifyResult:
    ok: bool
    broken_at: int | None
    count: int


_COLUMNS = (
    "seq, ts, event, user_id, user_name_enc, chat_id, draft_id, provider, model, "
    "payload_sha256, sent_text_enc, entity_counts, manual_added, manual_removed, outcome, "
    "error_type, prompt_tokens, completion_tokens, cost_usd, prev_mac, mac"
)


def _blob_hash(blob: bytes | None) -> str:
    return "" if blob is None else hashlib.sha256(blob).hexdigest()


def _canonical(row: tuple[Any, ...]) -> bytes:
    seq, ts, event, user_id, name_enc, chat_id, draft_id, provider, model = row[:9]
    payload_sha, sent_enc, counts, added, removed, outcome, error_type = row[9:16]
    prompt_tokens, completion_tokens, cost = row[16:19]
    body = {
        "seq": seq,
        "ts": ts,
        "event": event,
        "user_id": user_id,
        "user_name_sha": _blob_hash(name_enc),
        "chat_id": chat_id,
        "draft_id": draft_id,
        "provider": provider,
        "model": model,
        "payload_sha256": payload_sha,
        "sent_text_sha": _blob_hash(sent_enc),
        "entity_counts": counts,
        "manual_added": added,
        "manual_removed": removed,
        "outcome": outcome,
        "error_type": error_type,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": cost,
    }
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


class AuditLog:
    def __init__(self, cipher: FieldCipher) -> None:
        self._cipher = cipher
        self._key = cipher.derive_subkey(CHAIN_INFO)

    def _mac(self, prev_mac: str, row: tuple[Any, ...]) -> str:
        message = prev_mac.encode("ascii") + b"|" + _canonical(row)
        return hmac.new(self._key, message, hashlib.sha256).hexdigest()

    def append(self, conn: sqlite3.Connection, record: AuditRecord, *, ts: float) -> int:
        """Append one record. Call inside the caller's transaction. Returns its `seq`."""
        try:
            last = conn.execute(
                "SELECT seq, mac FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = 1 if last is None else int(last[0]) + 1
            prev = GENESIS if last is None else str(last[1])
            name_enc = self._cipher.encrypt(record.user_name, aad=f"audit_log.user_name:{seq}")
            sent_enc = (
                None
                if record.sent_text is None
                else self._cipher.encrypt(record.sent_text, aad=f"audit_log.sent_text:{seq}")
            )
            counts = json.dumps(record.entity_counts, sort_keys=True)
            row: tuple[Any, ...] = (
                seq,
                ts,
                record.event,
                record.user_id,
                name_enc,
                record.chat_id,
                record.draft_id,
                record.provider,
                record.model,
                record.payload_sha256,
                sent_enc,
                counts,
                record.manual_added,
                record.manual_removed,
                record.outcome,
                record.error_type,
                record.prompt_tokens,
                record.completion_tokens,
                record.cost_usd,
            )
            mac = self._mac(prev, row)
            conn.execute(
                "INSERT INTO audit_log (" + _COLUMNS + ") VALUES (" + ",".join("?" * 21) + ")",
                (*row, prev, mac),
            )
            return seq
        except (sqlite3.Error, DecryptionError, ValueError):
            raise AuditWriteError from None

    def verify(self, conn: sqlite3.Connection) -> VerifyResult:
        prev = GENESIS
        expected_seq = 1
        count = 0
        for row in conn.execute(f"SELECT {_COLUMNS} FROM audit_log ORDER BY rowid"):
            seq = int(row[0])
            count += 1
            if seq != expected_seq or row[19] != prev:
                return VerifyResult(False, seq, count)
            if not hmac.compare_digest(self._mac(prev, row[:19]), str(row[20])):
                return VerifyResult(False, seq, count)
            prev = str(row[20])
            expected_seq += 1
        return VerifyResult(True, None, count)

    def _decrypt_or_placeholder(self, blob: object, aad: str) -> str:
        """Decrypt one field; a damaged blob becomes a placeholder, the export goes on.

        `verify()` reports the same row as ALTERATO (the MAC covers the blob).
        """
        try:
            return self._cipher.decrypt(bytes(blob), aad=aad)  # type: ignore[call-overload]
        except DecryptionError:
            return UNREADABLE

    def rows(self, conn: sqlite3.Connection) -> list[AuditRow]:
        out: list[AuditRow] = []
        for row in conn.execute(f"SELECT {_COLUMNS} FROM audit_log ORDER BY seq"):
            seq = int(row[0])
            name = (
                ""
                if row[4] is None
                else self._decrypt_or_placeholder(row[4], f"audit_log.user_name:{seq}")
            )
            sent = (
                None
                if row[10] is None
                else self._decrypt_or_placeholder(row[10], f"audit_log.sent_text:{seq}")
            )
            record = AuditRecord(
                event=row[2],
                user_id=row[3],
                chat_id=row[5],
                draft_id=row[6],
                provider=row[7],
                model=row[8],
                payload_sha256=row[9],
                entity_counts=json.loads(row[11]),
                manual_added=row[12],
                manual_removed=row[13],
                outcome=row[14],
                user_name=name,
                sent_text=sent,
                error_type=row[15],
                prompt_tokens=row[16],
                completion_tokens=row[17],
                cost_usd=row[18],
            )
            out.append(AuditRow(seq, float(row[1]), record))
        return out

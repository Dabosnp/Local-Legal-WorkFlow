import hashlib
import uuid
from pathlib import Path

import pytest

from llw_core.cloud.store import MappingRow, NewDraft, Store
from llw_core.errors import CoreError, ErrorCode
from storage.db import open_db
from storage.field_cipher import FieldCipher

pytestmark = pytest.mark.anyio

NOW = 1_000_000.0


def _store(tmp_path: Path) -> Store:
    return Store(open_db(tmp_path / "llw.db"), FieldCipher(bytes(range(32))))


def _marker() -> str:
    return f"MARKER-PII-{uuid.uuid4()}"


def _new_draft(conversation_id: str, payload: bytes, **kw: object) -> NewDraft:
    return NewDraft(
        draft_id=str(uuid.uuid4()),
        conversation_id=conversation_id,
        user_id="u1",
        chat_id="chat-1",
        payload=payload,
        payload_sha256=hashlib.sha256(payload).hexdigest(),
        preview_sha256="p" * 64,
        entity_counts={"PERSONA": 1},
        now=NOW,
        ttl_s=100.0,
        **kw,  # type: ignore[arg-type]
    )


async def test_conversation_is_bound_to_chat_and_user(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = await store.conversation("chat-1", "u1")
    again = await store.conversation("chat-1", "u1")
    assert first.id == again.id
    with pytest.raises(CoreError) as info:
        await store.conversation("chat-1", "u2")
    assert info.value.code is ErrorCode.CONVERSATION_FORBIDDEN


async def test_mapping_roundtrip_and_aad_binding(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    value = _marker()
    await store.add_mappings(conv.id, [MappingRow("[PERSONA_1]", "PERSONA", value)])
    rows = await store.mappings(conv.id)
    assert rows == [MappingRow("[PERSONA_1]", "PERSONA", value)]
    assert value not in repr(rows)
    # Copy the blob to another row: it must not decrypt.
    conn = store.db.connection
    blob = conn.execute("SELECT value_enc FROM mappings").fetchone()[0]
    conn.execute("UPDATE mappings SET pseudonym='[PERSONA_2]', value_enc=?", (blob,))
    conn.execute("UPDATE mappings SET id='other'")
    with pytest.raises(CoreError) as info:
        await store.mappings(conv.id)
    assert info.value.code is ErrorCode.INTERNAL_ERROR
    assert value not in str(info.value)


async def test_conflicting_mapping_is_refused(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    await store.add_mappings(conv.id, [MappingRow("[PERSONA_1]", "PERSONA", "a" * 5)])
    await store.add_mappings(conv.id, [MappingRow("[PERSONA_1]", "PERSONA", "a" * 5)])
    with pytest.raises(CoreError):
        await store.add_mappings(conv.id, [MappingRow("[PERSONA_1]", "PERSONA", "b" * 5)])


async def test_draft_payload_is_encrypted_and_atomic_approval(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    payload = _marker().encode()
    draft_id = await store.create_draft(_new_draft(conv.id, payload))
    draft = await store.draft(draft_id)
    assert draft is not None and draft.state == "pending" and draft.payload == payload
    assert payload.decode() not in repr(draft)
    raw = store.db.connection.execute("SELECT payload_enc FROM drafts").fetchone()[0]
    assert payload not in raw
    sha = draft.payload_sha256
    assert await store.db.transaction(lambda c: store.mark_approved(c, draft_id, sha, NOW + 1))
    assert not await store.db.transaction(lambda c: store.mark_approved(c, draft_id, sha, NOW + 1))


async def test_approval_needs_matching_hash_and_time(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    draft_id = await store.create_draft(_new_draft(conv.id, b"abc"))
    sha = hashlib.sha256(b"abc").hexdigest()
    assert not await store.db.transaction(lambda c: store.mark_approved(c, draft_id, "0" * 64, NOW))
    assert not await store.db.transaction(
        lambda c: store.mark_approved(c, draft_id, sha, NOW + 200)
    )
    assert await store.db.transaction(lambda c: store.mark_approved(c, draft_id, sha, NOW + 50))


async def test_new_draft_expires_older_pending_ones(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    first = await store.create_draft(_new_draft(conv.id, b"one"))
    second = await store.create_draft(_new_draft(conv.id, b"two"))
    old = await store.draft(first)
    assert old is not None and old.state == "expired"
    current = await store.current_pending("u1", "chat-1", NOW + 1)
    assert current is not None and current.id == second
    assert await store.current_pending("u2", "chat-1", NOW + 1) is None
    assert await store.current_pending("u1", "chat-1", NOW + 500) is None


async def test_tampered_payload_is_a_service_error(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    draft_id = await store.create_draft(_new_draft(conv.id, b"payload"))
    conn = store.db.connection
    blob = bytearray(conn.execute("SELECT payload_enc FROM drafts").fetchone()[0])
    blob[-1] ^= 1
    conn.execute("UPDATE drafts SET payload_enc=?", (bytes(blob),))
    with pytest.raises(CoreError) as info:
        await store.draft(draft_id)
    assert info.value.code is ErrorCode.INTERNAL_ERROR


async def test_turns_are_ordered_and_encrypted(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    a, b = _marker(), _marker()
    await store.add_turns(conv.id, [("user", a), ("assistant", b)], NOW)
    assert await store.turns(conv.id) == [("user", a), ("assistant", b)]
    await store.add_turns(conv.id, [("user", "ciao")], NOW)
    assert [t[1] for t in await store.turns(conv.id)][-1] == "ciao"
    raw = store.db.connection.execute("SELECT content_enc FROM turns").fetchall()
    assert all(a.encode() not in r[0] for r in raw)


async def test_old_unapproved_payloads_are_purged(tmp_path: Path) -> None:
    store = _store(tmp_path)
    conv = await store.conversation("chat-1", "u1")
    draft_id = await store.create_draft(_new_draft(conv.id, b"old"))
    await store.purge_unapproved(NOW + 8 * 86400, retention_s=7 * 86400)
    row = store.db.connection.execute("SELECT payload_enc, state FROM drafts").fetchone()
    assert row[0] is None and row[1] == "expired"
    draft = await store.draft(draft_id)
    assert draft is not None and draft.payload == b""

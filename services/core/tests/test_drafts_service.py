import hashlib
import json
import uuid
from pathlib import Path

import pytest
from fakes import FakeAnonymizer

from llw_core.auth import UserContext
from llw_core.cloud import payload as payload_mod
from llw_core.cloud.anonymizer_client import AnonymizerClient
from llw_core.cloud.context import EmptyContextProvider, Passage
from llw_core.cloud.drafts import SEPARATOR, DraftService
from llw_core.cloud.preview import PreviewInput
from llw_core.cloud.prompt import CLOUD_SYSTEM_PROMPT
from llw_core.cloud.store import Store
from llw_core.errors import CoreError, ErrorCode
from llw_core.settings import Settings
from storage.db import open_db
from storage.field_cipher import FieldCipher

pytestmark = pytest.mark.anyio

NAME = "Ottorino Bergamaschi"
CF = "BRGTRN80A01H501Z"
PASSAGE_NAME = "Gennaro Esposito"


def _render(inp: PreviewInput) -> str:
    return f"preview {inp.draft_id} {len(inp.messages)}"


class _Provider:
    def __init__(self, passages: list[Passage]) -> None:
        self._passages = passages

    async def passages(self, user: UserContext, query: str) -> list[Passage]:
        return self._passages


def _setup(
    tmp_path: Path,
    settings: Settings,
    fake: FakeAnonymizer,
    provider: object | None = None,
) -> tuple[DraftService, Store]:
    store = Store(open_db(tmp_path / "llw.db"), FieldCipher(bytes(range(32))))
    service = DraftService(
        store,
        AnonymizerClient(fake.client(), "http://anonymizer:8000"),
        provider or EmptyContextProvider(),  # type: ignore[arg-type]
        settings,
        _render,
        clock=lambda: 1000.0,
    )
    return service, store


def _user(chat: str | None = "chat-1", uid: str = "u1") -> UserContext:
    return UserContext(user_id=uid, chat_id=chat)


async def test_payload_is_canonical_and_hash_matches_bytes(
    tmp_path: Path, settings: Settings
) -> None:
    fake = FakeAnonymizer({NAME: "PERSONA", CF: "CF"})
    service, store = _setup(tmp_path, settings, fake)
    created = await service.create(_user(), f"{NAME} ha CF {CF}")
    draft = await store.draft(created.draft_id)
    assert draft is not None
    body = json.loads(draft.payload)
    assert body["model"] == settings.cloud_model_alias
    assert body["messages"][0] == {"role": "system", "content": CLOUD_SYSTEM_PROMPT}
    assert body["messages"][-1] == {"role": "user", "content": "[PERSONA_1] ha CF [CF_1]"}
    assert draft.payload == payload_mod.canonical_bytes(body)
    assert draft.payload_sha256 == hashlib.sha256(draft.payload).hexdigest()
    assert NAME not in draft.payload.decode() and CF not in draft.payload.decode()
    assert created.counts == {"CF": 1, "PERSONA": 1}
    assert draft.entity_counts == created.counts
    assert draft.expires_at == 1000.0 + settings.draft_ttl_s
    for kind in draft.entity_counts:
        assert kind.isupper()


async def test_only_last_user_message_goes_through_and_context_is_never_openwebui(
    tmp_path: Path, settings: Settings
) -> None:
    fake = FakeAnonymizer({NAME: "PERSONA"})
    service, store = _setup(tmp_path, settings, fake)
    first = await service.create(_user(), f"Scrivi a {NAME}")
    draft = await store.draft(first.draft_id)
    assert draft is not None
    # The assistant answer of turn 1 is saved by approve (step 11); simulate it here.
    await store.add_turns(
        draft.conversation_id,
        [("user", "Scrivi a [PERSONA_1]"), ("assistant", "Gentile [PERSONA_1], ...")],
        1.0,
    )
    second = await service.create(_user(), f"E ora {NAME} risponde")
    d2 = await store.draft(second.draft_id)
    assert d2 is not None
    roles = [m["role"] for m in json.loads(d2.payload)["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert json.loads(d2.payload)["messages"][-1]["content"] == "E ora [PERSONA_1] risponde"
    # known_entities carried the earlier pseudonym (F-14): same token, no new one.
    assert fake.bodies[-1]["known_entities"] != []


async def test_context_passage_goes_through_the_same_analyze_call(
    tmp_path: Path, settings: Settings
) -> None:
    fake = FakeAnonymizer({NAME: "PERSONA", PASSAGE_NAME: "PERSONA"})
    provider = _Provider([Passage("doc-1", f"Verbale: {PASSAGE_NAME} presente")])
    service, store = _setup(tmp_path, settings, fake, provider)
    created = await service.create(_user(), f"Riassumi per {NAME}")
    assert len(fake.requests) == 1
    assert SEPARATOR in str(fake.bodies[0]["text"])
    draft = await store.draft(created.draft_id)
    assert draft is not None
    text = draft.payload.decode()
    assert PASSAGE_NAME not in text and "[PERSONA_2]" in text
    messages = json.loads(draft.payload)["messages"]
    assert messages[1]["role"] == "system" and "Verbale" in messages[1]["content"]


async def test_missing_chat_id_never_calls_the_anonymizer(
    tmp_path: Path, settings: Settings
) -> None:
    fake = FakeAnonymizer({NAME: "PERSONA"})
    service, _ = _setup(tmp_path, settings, fake)
    with pytest.raises(CoreError) as info:
        await service.create(_user(chat=None), NAME)
    assert info.value.code is ErrorCode.CHAT_ID_MISSING
    assert fake.requests == []


async def test_anonymizer_error_creates_nothing(tmp_path: Path, settings: Settings) -> None:
    fake = FakeAnonymizer({NAME: "PERSONA"}, status=503)
    service, store = _setup(tmp_path, settings, fake)
    with pytest.raises(CoreError) as info:
        await service.create(_user(), NAME)
    assert info.value.code is ErrorCode.ANON_BLOCKED
    conn = store.db.connection
    assert conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM mappings").fetchone()[0] == 0


async def test_entity_counts_hold_only_types_and_counts(tmp_path: Path, settings: Settings) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    fake = FakeAnonymizer({NAME: "PERSONA"})
    service, store = _setup(tmp_path, settings, fake)
    await service.create(_user(), f"{NAME} {marker}")
    raw = store.db.connection.execute("SELECT entity_counts FROM drafts").fetchone()[0]
    assert json.loads(raw) == {"PERSONA": 1}
    assert NAME not in raw and marker not in raw

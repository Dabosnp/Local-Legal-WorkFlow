"""Open WebUI Actions: static rules (AST) and behaviour against a fake core (plan 007 step 14)."""

import ast
import asyncio
import importlib.util
import io
import json
import sys
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

FUNCTIONS = Path(__file__).resolve().parents[3] / "config" / "openwebui" / "functions"
FILES = ("approva_e_invia.py", "modifica_mascherature.py")
ALLOWED_IMPORTS = {
    "asyncio",
    "json",
    "re",
    "urllib.request",
    "urllib.parse",
    "urllib.error",
    "typing",
    "uuid",
}
KEY = "k" * 40
OWUI_CHATS = "open_webui.models.chats"
USER = {"id": "u1", "role": "user", "name": "Collaboratore Prova"}


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name[:-3], FUNCTIONS / name)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", FILES)
def test_static_rules(name: str) -> None:
    source = (FUNCTIONS / name).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name in ALLOWED_IMPORTS, alias.name
        if isinstance(node, ast.ImportFrom):
            assert node.module in ALLOWED_IMPORTS | {"pydantic", OWUI_CHATS}, node.module
        if isinstance(node, ast.Raise):
            pytest.fail("raise nella Function")
    lowered = source.lower()
    for word in ("litellm", "anonymizer", "ollama", "anthropic"):
        assert word not in lowered
    urls = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and "http" in n.value
    ]
    assert urls == ["http://core:8000/drafts"]
    assert source.count("/run/secrets/core_internal_key") == 1
    assert "print(" not in source


@pytest.mark.parametrize("name", FILES)
def test_no_security_decisions_on_role_state_or_hash(name: str) -> None:
    tree = ast.parse((FUNCTIONS / name).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            text = ast.unparse(node)
            for word in ("role", "state", "sha", "expires"):
                assert word not in text, text


class _Resp:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.status = 200
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode()

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeCore:
    def __init__(self, approve_status: int = 200, display: str | None = None) -> None:
        self.calls: list[tuple[str, str, dict[str, str], Any]] = []
        self.approve_status = approve_status
        self.display = display
        self.approve_raises: Exception | None = None

    def urlopen(self, request: urllib.request.Request, timeout: float = 0) -> Any:
        body = json.loads(request.data) if request.data else None  # type: ignore[arg-type]
        self.calls.append(
            (request.get_method(), request.full_url, dict(request.header_items()), body)
        )
        url = request.full_url
        if url.endswith("/current"):
            return _Resp({"draft_id": "d" * 36, "payload_sha256": "a" * 64})
        if url.endswith("/approve"):
            if self.approve_raises is not None:
                raise self.approve_raises
            if self.approve_status != 200:
                err = {"error": {"message": "L'anteprima non corrisponde più.", "code": "x"}}
                raise urllib.error.HTTPError(
                    url,
                    self.approve_status,
                    "x",
                    Message(),
                    io.BytesIO(json.dumps(err).encode()),
                )
            answer: dict[str, Any] = {
                "content": "Risposta Mario", "warnings": ["w1"], "audit_seq": 2,
            }  # fmt: skip
            if self.display is not None:
                answer["display_markdown"] = self.display
            return _Resp(answer)
        return _Resp({"preview_markdown": "NUOVA ANTEPRIMA"})


class Harness:
    def __init__(self, answers: list[Any]) -> None:
        self.answers = list(answers)
        self.events: list[dict[str, Any]] = []
        self.dialogs: list[dict[str, Any]] = []

    async def emit(self, event: dict[str, Any]) -> None:
        self.events.append(event)

    async def call(self, event: dict[str, Any]) -> Any:
        self.dialogs.append(event)
        return self.answers.pop(0)


@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> FakeCore:
    fake = FakeCore()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    real_open = open

    def fake_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path) == "/run/secrets/core_internal_key":
            return io.StringIO(KEY + "\n")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr("builtins.open", fake_open)
    return fake


def _run(module: ModuleType, harness: Harness) -> None:
    action = module.Action()
    body = {"chat_id": "chat-1", "id": "msg-1", "messages": [{"content": "STALE"}]}
    asyncio.run(
        action.action(
            body,
            __user__=USER,
            __event_emitter__=harness.emit,
            __event_call__=harness.call,
        )
    )


def test_approve_uses_core_state_not_message_text(core: FakeCore) -> None:
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    methods = [(c[0], c[1].rsplit("/", 1)[-1]) for c in core.calls]
    assert methods == [("GET", "current"), ("POST", "approve")]
    headers = {k.lower(): v for k, v in core.calls[1][2].items()}
    assert headers["x-openwebui-user-id"] == "u1" and headers["x-openwebui-chat-id"] == "chat-1"
    assert headers["x-openwebui-user-role"] == "user"
    assert core.calls[1][3] == {"draft_sha256": "a" * 64}
    assert "dddddddd" in harness.dialogs[0]["data"]["message"]
    assert [e["type"] for e in harness.events] == ["status", "message", "status"]
    appended = harness.events[1]["data"]["content"]
    assert "Risposta Mario" in appended and "w1" in appended
    assert KEY not in json.dumps(harness.events) and KEY not in json.dumps(harness.dialogs)


def test_declined_confirmation_sends_nothing(core: FakeCore) -> None:
    harness = Harness([False])
    _run(_load("approva_e_invia.py"), harness)
    assert [c[0] for c in core.calls] == ["GET"]
    assert "nessun dato inviato" in harness.events[-1]["data"]["description"]


def test_core_error_message_is_shown_without_details(core: FakeCore) -> None:
    core.approve_status = 409
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    assert harness.events[-1]["data"]["description"] == "L'anteprima non corrisponde più."
    assert not any(e["type"] == "message" for e in harness.events)


def test_approve_transport_error_says_outcome_unknown_not_nothing_sent(core: FakeCore) -> None:
    core.approve_raises = TimeoutError()
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    text = harness.events[-1]["data"]["description"]
    assert "non noto" in text and "Nessun dato è stato inviato" not in text
    assert not any(e["type"] == "message" for e in harness.events)


def test_add_masking_patches_and_replaces_the_preview(core: FakeCore) -> None:
    harness = Harness(["1", "Marta Rossi", "persona"])
    _run(_load("modifica_mascherature.py"), harness)
    method, url, _, body = core.calls[1]
    assert method == "PATCH" and url.endswith("/" + "d" * 36)
    assert body == {
        "expected_sha256": "a" * 64,
        "add": [{"text": "Marta Rossi", "type": "PERSONA"}],
        "remove": [],
    }
    assert harness.events[0] == {"type": "replace", "data": {"content": "NUOVA ANTEPRIMA"}}


def test_remove_masking_needs_explicit_confirmation(core: FakeCore) -> None:
    declined = Harness(["2", "[PERSONA_1]", False])
    _run(_load("modifica_mascherature.py"), declined)
    assert [c[0] for c in core.calls] == ["GET"]
    assert "in chiaro" in declined.dialogs[-1]["data"]["message"]
    core.calls.clear()
    accepted = Harness(["2", "[PERSONA_1]", True])
    _run(_load("modifica_mascherature.py"), accepted)
    assert core.calls[1][3]["remove"] == ["[PERSONA_1]"]


def test_version_is_1_2_0() -> None:
    source = (FUNCTIONS / "approva_e_invia.py").read_text(encoding="utf-8")
    assert "version: 1.2.0" in source.split('"""')[1]


def test_display_markdown_replaces_the_message(core: FakeCore) -> None:
    core.display = "**Risposta del cloud**\n\ntesto completo"
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    kinds = [e["type"] for e in harness.events]
    assert kinds == ["status", "replace", "chat:completion", "status"]
    assert harness.events[1]["data"] == {"content": core.display}


def test_without_display_markdown_the_answer_is_appended_as_before(core: FakeCore) -> None:
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    assert [e["type"] for e in harness.events] == ["status", "message", "status"]
    assert "Risposta Mario" in harness.events[1]["data"]["content"]


def test_an_empty_display_markdown_falls_back_to_the_append(core: FakeCore) -> None:
    core.display = ""
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    assert [e["type"] for e in harness.events] == ["status", "message", "status"]


class FakeChats:
    """Stands for `open_webui.models.chats.Chats`: records upserts, merging like the real one."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.stored: dict[str, Any] = {"content": "ANTEPRIMA", "output": [{"type": "old"}]}

    async def upsert_message_to_chat_by_id_and_message_id(
        self, chat_id: str, message_id: str, message: dict[str, Any], *, touch: bool = True
    ) -> object:
        self.calls.append((chat_id, message_id, message))
        self.stored = {**self.stored, **message}
        return object()


@pytest.fixture
def chats(monkeypatch: pytest.MonkeyPatch) -> FakeChats:
    fake = FakeChats()
    pkg = ModuleType("open_webui")
    models = ModuleType("open_webui.models")
    mod = ModuleType(OWUI_CHATS)
    mod.Chats = fake  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "open_webui", pkg)
    monkeypatch.setitem(sys.modules, "open_webui.models", models)
    monkeypatch.setitem(sys.modules, OWUI_CHATS, mod)
    return fake


def _output_text(output: list[dict[str, Any]]) -> str:
    """Mirror of Open WebUI's get_output_text (v0.13.3): what the frontend renders."""
    texts = []
    for item in output:
        if item.get("type") != "message":
            continue
        texts.append("".join(str(p["text"]) for p in item["content"] if p.get("text") is not None))
    return "\n".join(t for t in texts if t.strip())


def test_display_is_persisted_in_content_and_output(core: FakeCore, chats: FakeChats) -> None:
    # Open WebUI v0.13.3 renders `output` over `content` and `replace` persists only content:
    # without this the approved answer stays invisible (T-51).
    core.display = "**Risposta del cloud**\n\ntesto [S1] completo"
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    assert [(c[0], c[1]) for c in chats.calls] == [("chat-1", "msg-1")]
    assert chats.stored["content"] == core.display
    assert _output_text(chats.stored["output"]) == core.display


def test_live_event_updates_output_without_done(core: FakeCore, chats: FakeChats) -> None:
    core.display = "risposta visibile"
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    live = [e for e in harness.events if e["type"] == "chat:completion"]
    assert len(live) == 1
    data = live[0]["data"]
    assert "done" not in data  # `done` would re-run the completion handlers of the frontend
    assert data["content"] == core.display and _output_text(data["output"]) == core.display


def test_without_open_webui_models_the_live_events_still_go_out(core: FakeCore) -> None:
    core.display = "risposta"
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    assert [e["type"] for e in harness.events] == ["status", "replace", "chat:completion", "status"]


def test_persistence_failure_does_not_break_the_action(core: FakeCore, chats: FakeChats) -> None:
    async def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db")

    chats.upsert_message_to_chat_by_id_and_message_id = boom  # type: ignore[method-assign]
    core.display = "risposta"
    harness = Harness([True])
    _run(_load("approva_e_invia.py"), harness)
    assert harness.events[-1]["data"]["description"] == "Inviato."

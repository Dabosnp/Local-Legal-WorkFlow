"""INV-1 / INV-11, core part: nothing reaches litellm without an approved, coherent draft.

Complements `test_fail_closed.py` (anonymizer part). Every test uses a spy gateway: any request
to litellm outside the one allowed approval fails the test. No real Anthropic call exists.
"""

import ast
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from _cloud_harness import Env, new_value
from fakes import FakeLiteLLM
from fastapi.routing import APIRoute, iter_route_contexts
from llw_core.cloud.context import Passage
from llw_core.settings import Settings
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "services" / "core" / "llw_core"


def _env(tmp_path: Path, name: str, **kw: Any) -> Env:
    return Env(tmp_path, {name: "PERSONA"}, **kw)


@pytest.mark.parametrize("status", [413, 500, 503, 504, 404, 422])
@pytest.mark.parametrize("stream", [False, True])
def test_anonymizer_failures_never_reach_litellm(
    tmp_path: Path, status: int, stream: bool
) -> None:
    name = new_value()
    env = _env(tmp_path, name, anon_status=status)
    r = env.chat(f"scrivi a {name}", stream=stream)
    assert r.status_code >= 400
    assert env.router.count("litellm") == 0
    assert env.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert env.audit_rows() == 0


def test_cloud_chat_never_calls_litellm_in_any_outcome(tmp_path: Path) -> None:
    name = new_value()
    env = _env(tmp_path, name)
    for stream in (False, True):
        assert env.chat(f"ciao {name}", stream=stream).status_code == 200
    assert env.chat("ciao", chat=None).status_code == 400
    assert env.router.count("litellm") == 0 and env.lite.requests == []


def _forge_leak(env: Env, name: str) -> str:
    from llw_core.cloud import payload as pm

    store = env.client.app.state.store  # type: ignore[attr-defined]
    row = env.conn.execute("SELECT id FROM drafts").fetchone()
    leaked = pm.build("studio-cloud", [{"role": "user", "content": f"x {name}"}], 10)
    sha = pm.sha256_hex(leaked)
    env.conn.execute(
        "UPDATE drafts SET payload_enc=?, payload_sha256=?",
        (store._enc(leaked.decode(), "drafts", "payload", row[0]), sha),
    )
    return sha


@pytest.mark.parametrize(
    "case",
    [
        "wrong_sha",
        "other_user",
        "other_chat",
        "expired",
        "superseded",
        "already_approved",
        "unknown_draft",
        "tampered_blob",
        "stored_hash_mismatch",
        "value_in_payload",
        "audit_unwritable",
    ],
)
def test_every_failed_check_sends_nothing_and_logs_no_send(
    tmp_path: Path, case: str
) -> None:
    name = new_value()
    env = _env(tmp_path, name)
    assert env.chat(f"scrivi a {name}").status_code == 200
    draft = env.current()
    sha: str | None = None
    kw: dict[str, Any] = {}
    if case == "wrong_sha":
        sha = "0" * 64
    elif case == "other_user":
        kw["user"] = "u-other"
    elif case == "other_chat":
        kw["chat"] = "chat-2"
    elif case == "expired":
        env.conn.execute("UPDATE drafts SET expires_at=1")
    elif case == "superseded":
        assert env.chat(f"altro {name}").status_code == 200
    elif case == "already_approved":
        env.conn.execute("UPDATE drafts SET state='approved'")
    elif case == "tampered_blob":
        blob = bytearray(
            env.conn.execute("SELECT payload_enc FROM drafts").fetchone()[0]
        )
        blob[-1] ^= 1
        env.conn.execute("UPDATE drafts SET payload_enc=?", (bytes(blob),))
    elif case == "stored_hash_mismatch":
        env.conn.execute("UPDATE drafts SET payload_sha256=?", ("2" * 64,))
        sha = "2" * 64
    elif case == "value_in_payload":
        sha = _forge_leak(env, name)
    elif case == "audit_unwritable":
        env.conn.execute("DROP TRIGGER audit_log_no_update")
        env.conn.execute("DROP TABLE audit_log")
        env.conn.execute("CREATE TABLE audit_log (x INTEGER)")
    if case == "unknown_draft":
        r = env.client.post(
            "/drafts/00000000-0000-0000-0000-000000000000/approve",
            json={"draft_sha256": "0" * 64},
            headers=env.h(),
        )
    else:
        r = env.approve(draft, sha, **kw)
    assert r.status_code >= 400
    assert env.router.count("litellm") == 0 and env.lite.requests == []
    if case != "audit_unwritable":
        assert env.audit_rows("send") == 0


def test_a_successful_approval_sends_exactly_once_after_the_send_record(
    tmp_path: Path,
) -> None:
    name = new_value()
    env = _env(tmp_path, name)
    env.chat(f"scrivi a {name}")
    assert env.router.count("litellm") == 0
    draft = env.current()
    assert env.approve(draft).status_code == 200
    assert env.router.count("litellm") == 1
    assert env.audit_rows("send") == 1 and env.audit_rows("result") == 1
    assert env.approve(draft).status_code == 409
    assert env.router.count("litellm") == 1
    sent = env.lite.requests[0].content
    assert hashlib.sha256(sent).hexdigest() == draft["payload_sha256"]
    assert json.loads(sent)["model"] == env.settings.cloud_model_alias


def _imports(path: Path) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
    return out


def test_single_path_to_litellm_is_structural() -> None:
    importers = [
        p.relative_to(CORE).as_posix()
        for p in CORE.rglob("*.py")
        if any(m.endswith("litellm_client") for m in _imports(p))
    ]
    assert importers == ["cloud/approve.py"]
    callers = []
    for path in CORE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "approve"
            ):
                callers.append(path.relative_to(CORE).as_posix())
    assert callers == ["api/drafts.py"]
    users = [
        p.relative_to(CORE).as_posix()
        for p in CORE.rglob("*.py")
        if "litellm_url" in p.read_text(encoding="utf-8")
    ]
    assert sorted(users) == ["cloud/approve.py", "health.py", "settings.py"]


def test_no_route_but_approve_can_reach_litellm(tmp_path: Path) -> None:
    name = new_value()
    env = _env(tmp_path, name)
    env.chat(f"scrivi a {name}")
    draft = env.current()
    contexts = [
        c
        for c in iter_route_contexts(env.client.app.routes)  # type: ignore[attr-defined]
        if isinstance(c.original_route, APIRoute)
    ]
    seen = 0
    for ctx in contexts:
        route = ctx.original_route
        assert isinstance(route, APIRoute)
        if route.path.endswith("/approve") or route.path in ("/ready", "/health"):
            continue
        path = route.path.replace("{draft_id}", draft["draft_id"])
        for method in route.methods or set():
            body = {
                "expected_sha256": draft["payload_sha256"],
                "remove": ["[PERSONA_1]"],
            }
            env.client.request(
                method,
                path + ("?format=csv" if "export" in path else ""),
                json=body if method in ("POST", "PATCH", "PUT") else None,
                headers=env.h(role="admin"),
            )
            seen += 1
    assert seen >= 4
    assert env.router.count("litellm") == 0


@pytest.mark.parametrize(
    "var", ["CLOUD_AUTO_APPROVE", "SKIP_PREVIEW", "LLW_CLOUD_DIRECT", "DRAFT_TTL_S"]
)
def test_no_environment_setting_skips_preview_or_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, var: str
) -> None:
    for value in ("1", "true", "0"):
        monkeypatch.setenv(var, value)
        name = new_value()
        try:
            env = _env(tmp_path / value, name)
        except ValidationError:
            continue  # refused at startup (DRAFT_TTL_S=0): even safer
        r = env.chat(f"scrivi a {name}")
        if r.status_code == 200:
            assert "Anteprima" in r.text
        assert env.router.count("litellm") == 0


def test_settings_reject_unknown_keys(tmp_path: Path) -> None:
    base = Env(tmp_path, {}).settings
    with pytest.raises(ValidationError):
        Settings(  # type: ignore[call-arg]
            _secrets_dir=tmp_path,
            audit_db_key_file=base.audit_db_key_file,
            local_model="m",
            cloud_auto_approve=True,
        )


def test_inv11_context_passages_reach_litellm_only_pseudonymized_after_approval(
    tmp_path: Path,
) -> None:
    name, other = new_value(), new_value("Kx")

    class Provider:
        async def passages(self, user: Any, query: str) -> list[Passage]:
            return [Passage("doc-1", f"Verbale con {other}")]

    lite = FakeLiteLLM("ok")
    env = Env(
        tmp_path, {name: "PERSONA", other: "PERSONA"}, lite=lite, context=Provider()
    )
    r = env.chat(f"riassumi per {name}")
    assert r.status_code == 200
    assert env.router.count("litellm") == 0
    assert len(env.anon.requests) == 1
    draft = env.current()
    assert env.approve(draft).status_code == 200
    sent = lite.requests[0].content.decode()
    assert "Verbale" in sent
    if other in sent or name in sent:
        pytest.fail("valore non pseudonimizzato nel payload")


# --- archive in cloud mode (plan 009, step 12): real retriever and index -----------------------

ARCHIVE_MODEL = "archivio-cloud-anonimizzato"


def _archive_env(tmp_path: Path, name: str, **kw: Any) -> Env:
    from _cloud_harness import archive_retrieval

    retrieval = archive_retrieval(tmp_path, f"Il canone mensile e di mille euro per {name}.")
    return Env(tmp_path, {name: "PERSONA"}, retrieval=retrieval, **kw)


@pytest.mark.parametrize("stream", [False, True])
def test_inv11_archive_chat_never_calls_litellm_in_any_outcome(
    tmp_path: Path, stream: bool
) -> None:
    name = new_value()
    env = _archive_env(tmp_path, name)
    assert env.chat("canone mensile", stream=stream, model=ARCHIVE_MODEL).status_code == 200
    assert env.chat("zzzz yyyy", stream=stream, model=ARCHIVE_MODEL).status_code == 200
    assert env.chat("[cliente=assente] canone", stream, ARCHIVE_MODEL).status_code == 200
    assert env.chat("[cliente=x]", stream=stream, model=ARCHIVE_MODEL).status_code == 200
    assert env.chat("canone", stream=stream, model=ARCHIVE_MODEL, chat=None).status_code == 400
    assert env.router.count("litellm") == 0 and env.lite.requests == []


@pytest.mark.parametrize("status", [413, 500, 503, 504, 404, 422])
def test_inv1_archive_with_a_failing_anonymizer_makes_no_draft_and_no_send(
    tmp_path: Path, status: int
) -> None:
    name = new_value()
    env = _archive_env(tmp_path, name, anon_status=status)
    r = env.chat("canone mensile", model=ARCHIVE_MODEL)
    assert r.status_code >= 400
    assert env.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert env.router.count("litellm") == 0 and env.audit_rows() == 0


def test_inv11_archive_passages_reach_litellm_only_pseudonymized_after_approval(
    tmp_path: Path,
) -> None:
    from _cloud_harness import ARCHIVE_FILE, ARCHIVE_FOLDER

    name = new_value()
    env = _archive_env(tmp_path, name, lite=FakeLiteLLM("Il canone [S1] per [PERSONA_1]"))
    r = env.chat("canone mensile", model=ARCHIVE_MODEL)
    assert r.status_code == 200 and env.router.count("litellm") == 0
    assert len(env.anon.requests) == 1  # the question and the passages in one call
    draft = env.current()
    assert env.approve(draft).status_code == 200
    sent = env.lite.requests[0].content.decode()
    assert "canone mensile e di mille euro" in sent and "[PERSONA_1]" in sent
    for forbidden in (name, ARCHIVE_FILE, ARCHIVE_FOLDER, "F1/"):
        if forbidden in sent:
            pytest.fail("valore non pseudonimizzato o percorso nel payload")


# --- practice, ambiguity and the list of the practices enabled (plan 010, step 8; D18) --------------


def _practice_env(tmp_path: Path, name: str, outside: str | None = None, **kw: Any) -> Env:
    from _cloud_harness import archive_retrieval

    retrieval = archive_retrieval(
        tmp_path, f"Il canone mensile e di mille euro per {name}.", outside
    )
    return Env(tmp_path, {name: "PERSONA"}, retrieval=retrieval, **kw)


def test_inv11_a_passage_outside_the_list_never_reaches_the_anonymizer_nor_litellm(
    tmp_path: Path,
) -> None:
    from _cloud_harness import OUTSIDE_FOLDER

    name, marker = new_value(), f"MARKER-PII-{new_value('Out')}"
    env = _practice_env(
        tmp_path, name, outside=f"Il canone mensile e di mille euro: {marker}.",
        lite=FakeLiteLLM("Canone [S1]"),
    )  # fmt: skip
    # one candidate only, and the outside passage is the nearest: only a pre-filter finds the other
    assert env.chat("canone mensile", model=ARCHIVE_MODEL).status_code == 200
    assert env.router.count("litellm") == 0
    seen = " ".join(r.content.decode() for r in env.anon.requests)
    assert "canone mensile" in seen and marker not in seen and OUTSIDE_FOLDER not in seen
    draft = env.current()
    assert env.approve(draft).status_code == 200
    sent = env.lite.requests[0].content.decode()
    if marker in sent or OUTSIDE_FOLDER in sent:
        pytest.fail("brano fuori elenco nel payload")


def test_inv1_practice_ambiguity_and_blocks_never_reach_the_anonymizer_nor_litellm(
    tmp_path: Path,
) -> None:
    from _cloud_harness import OUTSIDE_FOLDER

    name = new_value()
    env = _practice_env(tmp_path, name, outside="Altro testo senza nomi.")
    # a practice named in the question, in the list and not in the list, a reset, a choice
    assert env.chat("pratica ClienteMARKERFOLDER canone", model=ARCHIVE_MODEL).status_code == 200
    drafts = env.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
    assert drafts == 1 and env.router.count("litellm") == 0
    before = len(env.anon.requests)
    for text in (f"pratica {OUTSIDE_FOLDER} canone", "[pratica=tutte]", "[pratica=Inesistente]"):
        assert env.chat(text, model=ARCHIVE_MODEL).status_code == 200
    # outside the list, a reset and a filter-only message: nothing anonymized, no new draft
    assert len(env.anon.requests) == before
    assert env.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == drafts
    # a reset with a real question is a normal draft, still restricted to the list
    assert env.chat("[pratica=tutte] canone mensile", model=ARCHIVE_MODEL).status_code == 200
    assert len(env.anon.requests) == before + 1
    assert env.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == drafts + 1
    assert env.router.count("litellm") == 0 and env.lite.requests == []


def test_inv1_an_empty_or_unreadable_list_makes_no_draft_and_no_send(tmp_path: Path) -> None:
    name = new_value()
    for kind in ("empty", "missing", "unreadable"):
        sub = tmp_path / kind
        sub.mkdir()
        listing = sub / "pratiche.txt"
        if kind == "empty":
            listing.write_text("# nessuna\n", encoding="utf-8")
        elif kind == "unreadable":
            listing.mkdir()
        env = _practice_env(sub, name, cloud_archive_allowlist_file=listing)
        r = env.chat("canone mensile", model=ARCHIVE_MODEL)
        assert (r.status_code == 503) is (kind == "unreadable")
        assert env.conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
        assert env.anon.requests == [] and env.router.count("litellm") == 0

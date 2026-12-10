"""INV-4, core part: the mapping table (real values) never leaves its encrypted columns.

The synthetic real values are searched in: the body sent to litellm, every clear column of
the database, the raw bytes of llw.db/-wal/-shm, the CSV export, the logs, the repr of the
record types and the text of the exceptions raised by the `cloud` and `audit` modules.
Complements `test_mapping_leak.py` (anonymizer part).
"""

import ast
from pathlib import Path

import pytest
from _cloud_harness import Env, new_value
from llw_core.audit.chain import AuditWriteError
from llw_core.cloud.anonymizer_client import AnonymizerClient
from llw_core.cloud.litellm_client import CloudSendError
from llw_core.cloud.masking import MaskingError
from llw_core.errors import CoreError, ErrorCode
from llw_eval_anon import synth_codes
from storage.field_cipher import DecryptionError
from storage.schema import SENSITIVE_COLUMNS

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "services" / "core" / "llw_core"
CF_VALUE = synth_codes.codice_fiscale("Verdi", "Luca", 1990, 5, 17, False, "F205")


def _no(values: list[str], *texts: object) -> None:
    for text in texts:
        rendered = text if isinstance(text, str) else repr(text)
        for value in values:
            if value in rendered:
                pytest.fail("valore reale in un luogo vietato")


def _bytes_have(raw: bytes, values: list[str]) -> bool:
    return any(v.encode("utf-8") in raw or v.encode("utf-16-le") in raw for v in values)


def test_real_values_stay_in_encrypted_columns_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    name = new_value("Mar")
    values = [name, CF_VALUE]
    env = Env(tmp_path, {name: "PERSONA", CF_VALUE: "CF"}, lite=None)
    assert env.chat(f"{name} ha cf {CF_VALUE}").status_code == 200
    draft = env.current()
    patched = env.client.patch(
        f"/drafts/{draft['draft_id']}",
        json={"expected_sha256": draft["payload_sha256"], "add": []},
        headers=env.h(),
    )
    assert patched.status_code == 200
    assert env.approve(env.current()).status_code == 200
    csv = env.client.get("/audit/export?format=csv", headers=env.h(role="admin"))
    assert csv.status_code == 200

    # 1. body sent to the gateway
    _no(values, env.lite.requests[0].content.decode("utf-8"))
    # 2. clear columns of every table
    conn = env.conn
    for table, sensitive in SENSITIVE_COLUMNS.items():
        cols = [
            r[1]
            for r in conn.execute(f"PRAGMA table_info({table})")
            if r[1] not in sensitive
        ]
        for row in conn.execute(f"SELECT {', '.join(cols)} FROM {table}"):
            _no(values, *[str(c) for c in row])
    # 3. raw files
    conn.execute("PRAGMA wal_checkpoint(FULL)")
    raw = b"".join(
        p.read_bytes()
        for p in (env.db_path, Path(f"{env.db_path}-wal"), Path(f"{env.db_path}-shm"))
        if p.exists()
    )
    assert not _bytes_have(raw, values)
    # 4. CSV
    _no(values, csv.content.decode("utf-8-sig"))
    # 5. logs
    out = capsys.readouterr()
    _no(values, out.out, out.err)


def test_repr_of_record_types_hides_values(tmp_path: Path) -> None:
    import asyncio

    name = new_value("Mar")
    env = Env(tmp_path, {name: "PERSONA"})
    env.chat(f"scrivi a {name}")
    env.approve(env.current())
    store = env.client.app.state.store  # type: ignore[attr-defined]
    audit = env.client.app.state.audit  # type: ignore[attr-defined]
    draft_id = env.conn.execute("SELECT id FROM drafts").fetchone()[0]
    draft = asyncio.run(store.draft(draft_id))
    mapping = asyncio.run(store.mappings(draft.conversation_id))
    rows = audit.rows(env.conn)
    anon = AnonymizerClient(env.anon.client(), "http://anonymizer:8000")
    analysis = asyncio.run(anon.analyze(f"x {name}", "c", []))
    for obj in (draft, mapping, mapping[0], analysis, rows, rows[0], rows[0].record):
        for rendered in (repr(obj), str(obj), f"{obj}"):
            _no([name], rendered)
    _no(
        [name], repr(draft.payload)
    )  # the pseudonymized payload has no real value either


def test_exceptions_of_cloud_and_audit_modules_carry_no_values() -> None:
    value = new_value("Mar")
    errors: list[BaseException] = [
        AuditWriteError(),
        MaskingError(),
        DecryptionError(),
        CloudSendError(ErrorCode.CLOUD_ERROR, "provider_error"),
        CoreError(ErrorCode.ANON_BLOCKED),
        CoreError(ErrorCode.DRAFT_CHANGED),
    ]
    for exc in errors:
        _no([value], str(exc), repr(exc))
        assert exc.__cause__ is None


def _cloud_audit_modules() -> list[Path]:
    return sorted((CORE / "cloud").glob("*.py")) + sorted((CORE / "audit").glob("*.py"))


def test_cloud_and_audit_modules_never_print_and_log_constant_events() -> None:
    modules = _cloud_audit_modules()
    assert len(modules) >= 15
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id == "print":
                pytest.fail(f"print in {path.name}")
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "_log"
            ):
                first = node.args[0] if node.args else None
                assert isinstance(first, ast.Constant) and isinstance(
                    first.value, str
                ), path.name
                assert len(node.args) == 1, path.name  # no %-style args


def test_archive_sources_and_values_stay_out_of_payload_registry_and_logs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from _cloud_harness import ARCHIVE_FILE, ARCHIVE_FOLDER, ARCHIVE_PATH, archive_retrieval
    from fakes import FakeLiteLLM

    name = new_value("Mar")
    retrieval = archive_retrieval(tmp_path, f"Il canone mensile e di mille euro per {name}.")
    env = Env(
        tmp_path, {name: "PERSONA"}, retrieval=retrieval, lite=FakeLiteLLM("Canone [S1] per [PERSONA_1]")  # noqa: E501
    )
    assert env.chat("canone mensile", model="archivio-cloud-anonimizzato").status_code == 200
    draft = env.current()
    approved = env.approve(draft)
    assert approved.status_code == 200
    # the user sees the sources (path and page); the payload, the registry and the logs do not
    assert ARCHIVE_PATH in approved.json()["content"]
    csv = env.client.get("/audit/export?format=csv", headers=env.h(role="admin"))
    sent = env.lite.requests[0].content.decode("utf-8")
    out = capsys.readouterr()
    for forbidden in (name, ARCHIVE_FILE, ARCHIVE_FOLDER):
        _no([forbidden], sent, csv.content.decode("utf-8-sig"), out.out, out.err)
    # clear columns of the database: no path, no file name
    for table, sensitive in SENSITIVE_COLUMNS.items():
        cols = [r[1] for r in env.conn.execute(f"PRAGMA table_info({table})") if r[1] not in sensitive]
        for row in env.conn.execute(f"SELECT {', '.join(cols)} FROM {table}"):
            _no([name, ARCHIVE_FILE, ARCHIVE_FOLDER], *[str(c) for c in row])
    env.conn.execute("PRAGMA wal_checkpoint(FULL)")
    raw = b"".join(
        p.read_bytes()
        for p in (env.db_path, Path(f"{env.db_path}-wal"), Path(f"{env.db_path}-shm"))
        if p.exists()
    )
    assert not _bytes_have(raw, [name, ARCHIVE_FILE, ARCHIVE_FOLDER])


def test_inv4_practice_names_in_the_header_never_reach_payload_registry_or_logs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The practice comes from the history header, not from the text of the question."""
    from _cloud_harness import ARCHIVE_FILE, ARCHIVE_FOLDER, archive_retrieval
    from fakes import FakeLiteLLM

    name = new_value("Mar")
    retrieval = archive_retrieval(tmp_path, f"Il canone mensile e di mille euro per {name}.")
    env = Env(
        tmp_path, {name: "PERSONA"}, retrieval=retrieval, lite=FakeLiteLLM("Canone [S1] per [PERSONA_1]")  # noqa: E501
    )
    header = f"**Pratica in uso:** {ARCHIVE_FOLDER} (sottocartelle comprese)\n\nrisposta"
    body = {
        "model": "archivio-cloud-anonimizzato",
        "messages": [
            {"role": "assistant", "content": header},
            {"role": "user", "content": "canone mensile"},
        ],
    }
    r = env.client.post("/v1/chat/completions", json=body, headers=env.h())
    assert r.status_code == 200 and "Pratica in uso" in r.json()["choices"][0]["message"]["content"]
    draft = env.current()
    assert env.approve(draft).status_code == 200
    csv = env.client.get("/audit/export?format=csv", headers=env.h(role="admin"))
    sent = env.lite.requests[0].content.decode("utf-8")
    out = capsys.readouterr()
    for forbidden in (name, ARCHIVE_FILE, ARCHIVE_FOLDER, "Pratica in uso"):
        _no([forbidden], sent, csv.content.decode("utf-8-sig"), out.out, out.err)
    for table, sensitive in SENSITIVE_COLUMNS.items():
        cols = [r[1] for r in env.conn.execute(f"PRAGMA table_info({table})") if r[1] not in sensitive]
        for row in env.conn.execute(f"SELECT {', '.join(cols)} FROM {table}"):
            _no([name, ARCHIVE_FILE, ARCHIVE_FOLDER], *[str(c) for c in row])

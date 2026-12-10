"""E2E smoke of the cloud flow with the mock provider (plan 007, step 16).

Precondition: the stack runs with the test override
    docker compose -f compose.yml -f tests/integration/compose.test-cloud.yml up -d --build --wait
so that litellm answers with `mock_response` and has NO egress network: it cannot reach any
provider. The test FAILS (never skips) if litellm is attached to `egress`.

The whole scenario runs inside the `webui` container (it knows the internal key) from a script
sent through stdin; the script prints ONE JSON line of booleans, counts and status codes. Real
values never leave the container; the logs of every service are searched here, in memory.
"""

import json
import subprocess
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from _compose import containers, docker  # type: ignore[import-not-found]
from llw_eval_anon import synth_codes

SERVICES = ("webui", "core", "anonymizer", "ollama", "litellm")
CF = synth_codes.codice_fiscale("Verdi", "Luca", 1990, 5, 17, False, "F205")
IBAN = synth_codes.iban_it("99001", "00100", "000012345678")

SCRIPT = """\
import csv, io, json, re, urllib.request, urllib.error
cfg = json.loads(CFG)
key = open("/run/secrets/core_internal_key").read().strip()

def call(method, path, user, role, body=None, chat=None):
    headers = {"Authorization": "Bearer " + key, "X-OpenWebUI-User-Id": user,
               "X-OpenWebUI-User-Role": role, "Content-Type": "application/json"}
    if chat:
        headers["X-OpenWebUI-Chat-Id"] = chat
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request("http://core:8000" + path, data=data, headers=headers,
                                 method=method)
    try:
        resp = urllib.request.urlopen(req, timeout=170)
        return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")

out = {}
user, chat = cfg["user"], cfg["chat"]
text = cfg["name"] + " cf " + cfg["cf"] + " iban " + cfg["iban"] + " " + cfg["marker"]
if cfg["mode"] == "flow":
    st, raw = call("POST", "/v1/chat/completions", user, "user", {
        "model": "studio-cloud-anonimizzato", "stream": False,
        "messages": [{"role": "user", "content": text}]}, chat)
    preview = json.loads(raw)["choices"][0]["message"]["content"] if st == 200 else ""
    sent_part = preview.split("**Messaggio che verr")[-1].split("<details>")[0]
    out["chat_status"] = st
    out["highlighted"] = len(re.findall(r"`\\[[A-Z_]+_[0-9]+\\]`", sent_part))
    out["values_absent_in_text"] = all(v not in sent_part for v in (cfg["cf"], cfg["iban"]))
    st, raw = call("GET", "/drafts/current", user, "user", None, chat)
    draft = json.loads(raw)
    did, sha = draft["draft_id"], draft["payload_sha256"]
    out["wrong_hash_status"] = call("POST", "/drafts/" + did + "/approve", user, "user",
                                    {"draft_sha256": "0" * 64}, chat)[0]
    st, raw = call("POST", "/drafts/" + did + "/approve", user, "user",
                   {"draft_sha256": sha}, chat)
    out["approve_status"] = st
    if st == 200:
        res = json.loads(raw)
        out["reidentified"] = cfg["cf"] in res["content"]
        out["placeholder_99_kept"] = "[CF_99]" in res["content"]
        out["warnings"] = len(res["warnings"])
    out["second_approve_status"] = call("POST", "/drafts/" + did + "/approve", user, "user",
                                        {"draft_sha256": sha}, chat)[0]
    st, raw = call("GET", "/audit/export?format=csv", "admin-smoke", "admin")
    rows = list(csv.reader(io.StringIO(raw.lstrip("\\ufeff")), delimiter=";"))[1:]
    mine = [r for r in rows if r[11] == sha]
    out["export_status"] = st
    out["send_rows"] = len([r for r in mine if r[4] == "send"])
    out["result_rows"] = len([r for r in mine if r[4] == "result"])
    out["integrity_ok"] = all(r[-1] == "OK" for r in rows)
    out["export_has_real_values"] = any(v in raw for v in (cfg["cf"], cfg["iban"]))
elif cfg["mode"] == "archive":
    st, raw = call("POST", "/v1/chat/completions", user, "user", {
        "model": "archivio-cloud-anonimizzato", "stream": False,
        "messages": [{"role": "user", "content": cfg["question"]}]}, chat)
    preview = json.loads(raw)["choices"][0]["message"]["content"] if st == 200 else ""
    out["chat_status"] = st
    out["has_source_legend"] = "Fonti dell" in preview and ".pdf" in preview.replace("\\\\", "")
    st, raw = call("GET", "/drafts/current", user, "user", None, chat)
    draft = json.loads(raw) if st == 200 else {}
    payload = json.dumps(draft.get("pseudonymized_messages", []))
    out["payload_has_labels"] = "[S1]" in payload
    out["payload_has_paths"] = ".pdf" in payload or ".docx" in payload
    did, sha = draft.get("draft_id", ""), draft.get("payload_sha256", "")
    st, raw = call("POST", "/drafts/" + did + "/approve", user, "user", {"draft_sha256": sha}, chat)
    out["approve_status"] = st
    if st == 200:
        content = json.loads(raw)["content"]
        out["answer_has_sources"] = "\\n\\nFonti verificate dal sistema:\\n[1] " in content and ".pdf" in content
        out["answer_has_raw_label"] = "[S1]" in content.split("\\n\\nFonti verificate dal sistema:")[0]
    st, raw = call("GET", "/audit/export?format=csv", "admin-smoke", "admin")
    rows = list(csv.reader(io.StringIO(raw.lstrip("\ufeff")), delimiter=";"))[1:]
    out["registry_has_paths"] = ".pdf" in raw
    out["registry_rows"] = len([r for r in rows if len(r) > 11 and r[11] == sha])
else:
    st, raw = call("POST", "/v1/chat/completions", user, "user", {
        "model": "studio-cloud-anonimizzato", "stream": False,
        "messages": [{"role": "user", "content": text}]}, chat)
    out["chat_status"] = st
    out["error_code"] = json.loads(raw).get("error", {}).get("code")
    out["says_no_send"] = "Nessun invio" in raw
print(json.dumps(out))
"""


ARCHIVE_QUESTION = "Quale somma è richiesta per la fattura n. 907/2026 nel diffida riguardante Verdi?"


def _probe(
    mode: str, name: str, marker: str, user: str, chat: str
) -> dict[str, object]:
    cid = containers().get("webui")
    if cid is None:
        pytest.fail("container webui non in esecuzione")
    cfg = {
        "mode": mode,
        "name": name,
        "cf": CF,
        "iban": IBAN,
        "marker": marker,
        "user": user,
        "chat": chat,
        "question": ARCHIVE_QUESTION,
    }
    script = "CFG = " + repr(json.dumps(cfg)) + "\n" + SCRIPT
    result = subprocess.run(
        ["docker", "exec", "-i", cid, "python", "-"],
        input=script.encode("utf-8"),
        capture_output=True,
        timeout=400,
        check=False,
    )
    lines = result.stdout.decode("utf-8", errors="replace").strip().splitlines()
    try:
        data = json.loads(lines[-1])
    except (IndexError, ValueError):
        pytest.fail("sonda cloud: output non valido")
    assert isinstance(data, dict)
    return data


def _logs_since(since: str) -> str:
    out = subprocess.run(
        ["docker", "compose", "-p", "llw", "logs", "--no-color", "--since", since],
        capture_output=True,
        timeout=120,
        check=False,
    )
    return (out.stdout + out.stderr).decode("utf-8", errors="replace")


def _wait_healthy(service: str, timeout_s: int = 240) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        cid = containers().get(service)
        if cid:
            state = docker("inspect", "--format", "{{.State.Health.Status}}", cid)
            if state.stdout.decode().strip() == "healthy":
                return
        time.sleep(3)
    pytest.fail(f"{service} non healthy")


def _check_preconditions() -> None:
    for svc in ("core", "anonymizer", "litellm"):
        _wait_healthy(svc)
    found = containers()
    for svc in SERVICES:
        if svc not in found:
            pytest.fail(f"container {svc} non in esecuzione")
    networks = docker(
        "inspect", "--format", "{{json .NetworkSettings.Networks}}", found["litellm"]
    ).stdout.decode()
    names = set(json.loads(networks))
    if any(n.endswith("egress") for n in names):
        pytest.fail(
            "litellm ha la rete egress: avviare lo stack con l'override di test"
        )
    mounts = docker(
        "inspect", "--format", "{{json .Mounts}}", found["litellm"]
    ).stdout.decode()
    if "config.test.yaml" not in mounts:
        pytest.fail(
            "litellm non usa config.test.yaml: avviare lo stack con l'override di test"
        )


@pytest.mark.docker
def test_cloud_flow_with_mock_provider() -> None:
    _check_preconditions()
    marker = f"MARKER-PII-{uuid.uuid4()}"
    name = "Ottorino Bergamaschi"
    user, chat = f"smoke-{uuid.uuid4()}", f"chat-{uuid.uuid4()}"
    since = (datetime.now(UTC) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    flow = _probe("flow", name, marker, user, chat)
    assert flow["chat_status"] == 200
    assert isinstance(flow["highlighted"], int) and flow["highlighted"] >= 2
    assert flow["values_absent_in_text"] is True
    assert flow["wrong_hash_status"] == 409
    assert flow["approve_status"] == 200
    assert flow["reidentified"] is True and flow["placeholder_99_kept"] is True
    assert flow["warnings"] == 1
    assert flow["second_approve_status"] == 409
    assert flow["export_status"] == 200
    assert flow["send_rows"] == 1 and flow["result_rows"] == 1
    assert flow["integrity_ok"] is True
    assert flow["export_has_real_values"] is False

    logs = _logs_since(since)
    for secret in (marker, CF, IBAN, name):
        if secret in logs:
            pytest.fail("valore reale nei log dei servizi")
    assert '"event": "draft_created"' in logs and '"event": "cloud_send"' in logs

    # Anonymizer down: nothing is sent, the error says so.
    sends_before = logs.count('"event": "cloud_send"')
    subprocess.run(
        ["docker", "compose", "-p", "llw", "stop", "anonymizer"],
        check=True,
        timeout=120,
    )
    try:
        down = _probe("down", name, marker, user, f"chat-{uuid.uuid4()}")
        assert down["chat_status"] == 503 and down["error_code"] == "anon_blocked"
        assert down["says_no_send"] is True
        assert _logs_since(since).count('"event": "cloud_send"') == sends_before
    finally:
        subprocess.run(
            ["docker", "compose", "-p", "llw", "start", "anonymizer"],
            check=False,
            timeout=180,
        )
        _wait_healthy("anonymizer")


@pytest.mark.docker
def test_archive_cloud_flow_with_mock_provider() -> None:
    """Plan 009, step 13: archive passages through preview, approval and registry.

    Same preconditions as above, plus an indexed archive: the stack of the test must index the
    synthetic corpus of `eval-rag` (ARCHIVE_PATH pointing at it), never real documents.
    """
    _check_preconditions()
    marker = f"MARKER-PII-{uuid.uuid4()}"
    user, chat = f"smoke-{uuid.uuid4()}", f"chat-{uuid.uuid4()}"
    since = (datetime.now(UTC) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    flow = _probe("archive", "Ottorino Bergamaschi", marker, user, chat)
    assert flow["chat_status"] == 200
    assert flow["has_source_legend"] is True  # the legend shows the file names locally
    assert flow["payload_has_labels"] is True and flow["payload_has_paths"] is False
    assert flow["approve_status"] == 200
    assert flow["answer_has_sources"] is True and flow["answer_has_raw_label"] is False
    assert flow["registry_has_paths"] is False and flow["registry_rows"] == 2
    logs = _logs_since(since)
    for secret in (marker, ".pdf", "Verdi Sergio"):
        if secret in logs:
            pytest.fail("valore reale o percorso nei log dei servizi")

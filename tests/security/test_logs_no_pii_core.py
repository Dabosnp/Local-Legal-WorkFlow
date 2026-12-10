"""INV-5, core part of the cloud flow: no marker in logs, stdout, stderr or error bodies.

The marker travels in the prompt, in the (fake) provider answer and in the error bodies of the
anonymizer and the gateway; the whole flow runs: chat, GET, PATCH, approve, export.
"""

import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from _cloud_harness import Env, marker, new_value
from fakes import FakeLiteLLM


def _events(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def test_full_cloud_flow_logs_no_marker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    m1, m2 = marker(), marker()
    name = new_value("Mar")
    env = Env(tmp_path, {name: "PERSONA"}, lite=FakeLiteLLM(f"{m2} per [PERSONA_1]"))
    with caplog.at_level(logging.DEBUG):
        r = env.chat(f"scrivi a {name} {m1}")
        assert r.status_code == 200
        draft = env.current()
        env.client.get(f"/drafts/{draft['draft_id']}", headers=env.h())
        patched = env.client.patch(
            f"/drafts/{draft['draft_id']}",
            json={
                "expected_sha256": draft["payload_sha256"],
                "add": [],
                "remove": ["[PERSONA_1]"],
            },
            headers=env.h(),
        )
        assert patched.status_code == 200
        draft = env.current()
        approved = env.approve(draft)
        assert approved.status_code == 200
        env.client.get("/audit/export?format=csv", headers=env.h(role="admin"))
        env.client.post("/v1/chat/completions", json={"bad": m1}, headers=env.h())
        env.client.get(f"/nope/{m1}?x={m1}", headers=env.h())
    captured = capsys.readouterr()
    logged = "\n".join(r.getMessage() for r in caplog.records)
    everything = captured.out + captured.err + logged
    for secret in (m1, m2, name):
        if secret in everything:
            pytest.fail("contenuto nei log")
    names = {e["event"] for e in _events(captured.out)}
    assert {"draft_created", "cloud_send", "audit_export", "draft_patched"} <= names


def test_error_bodies_of_dependencies_are_not_logged_or_returned(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    m = marker()
    name = new_value("Mar")

    def lite(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": m}})

    env = Env(tmp_path, {name: "PERSONA"}, lite=None)
    env.router.handlers["litellm"] = lite
    env.chat(f"scrivi a {name}")
    r = env.approve(env.current())
    assert r.status_code == 502 and m not in r.text
    env2 = Env(tmp_path / "b", {name: "PERSONA"}, anon_status=500)
    r2 = env2.chat(f"scrivi a {name} {m}")
    assert r2.status_code >= 400 and m not in r2.text and name not in r2.text
    out = capsys.readouterr()
    for secret in (m, name):
        if secret in out.out + out.err:
            pytest.fail("contenuto nei log")
    events = {e["event"] for e in _events(out.out)}
    assert "cloud_send" in events


def test_archive_cloud_flow_logs_no_marker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    from _cloud_harness import ARCHIVE_FILE, ARCHIVE_FOLDER, archive_retrieval

    m1, m2 = marker(), marker()
    name = new_value("Mar")
    retrieval = archive_retrieval(tmp_path, f"Il canone mensile e di mille euro per {name} {m2}.")
    env = Env(
        tmp_path, {name: "PERSONA"}, retrieval=retrieval, lite=FakeLiteLLM(f"{m1} [S1] [S9]")
    )
    with caplog.at_level(logging.DEBUG):
        assert env.chat(f"canone mensile {m1}", model="archivio-cloud-anonimizzato").status_code == 200
        assert env.approve(env.current()).status_code == 200
        env.chat(f"[cliente={m1}] canone {m1}", model="archivio-cloud-anonimizzato")
    captured = capsys.readouterr()
    logged = "\n".join(r.getMessage() for r in caplog.records)
    everything = captured.out + captured.err + logged
    for secret in (m1, m2, name, ARCHIVE_FILE, ARCHIVE_FOLDER):
        if secret in everything:
            pytest.fail("contenuto nei log")

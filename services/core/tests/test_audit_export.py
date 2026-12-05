import csv
import io
import uuid

import pytest
from fakes import FakeAnonymizer, FakeLiteLLM
from fastapi.testclient import TestClient
from helpers_cloud import CF, NAME, chat_body, headers, make_app

from llw_core.audit.chain import AuditRecord
from llw_core.audit.export import neutralize
from llw_core.settings import Settings


def _sent(settings: Settings, auth: dict[str, str], text: str | None = None) -> TestClient:
    client, _ = make_app(settings, FakeAnonymizer({NAME: "PERSONA", CF: "CF"}), FakeLiteLLM())
    body = chat_body(text) if text else chat_body()
    assert client.post("/v1/chat/completions", json=body, headers=headers(auth)).status_code == 200
    draft = client.get("/drafts/current", headers=headers(auth)).json()
    r = client.post(
        f"/drafts/{draft['draft_id']}/approve",
        json={"draft_sha256": draft["payload_sha256"]},
        headers=headers(auth),
    )
    assert r.status_code == 200
    return client


def _rows(content: bytes) -> list[list[str]]:
    assert content.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(io.StringIO(content.decode("utf-8-sig")), delimiter=";"))


def test_admin_gets_a_csv_with_chain_integrity(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client = _sent(settings, auth_headers)
    r = client.get("/audit/export?format=csv", headers=headers(auth_headers, role="admin"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = _rows(r.content)
    assert rows[0][0] == "data_ora" and rows[0][-1] == "integrita"
    assert [x[4] for x in rows[1:]] == ["send", "result"]
    assert all(x[-1] == "OK" for x in rows[1:])
    assert rows[1][1] == "Collaboratore Prova (u-test)"
    assert "[PERSONA_1]" in rows[1][12]
    assert NAME not in r.text and CF not in r.text


def test_tampering_is_visible_in_the_integrity_column(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client = _sent(settings, auth_headers)
    conn = client.app.state.store.db.connection  # type: ignore[attr-defined]
    conn.execute("DROP TRIGGER audit_log_no_update")
    conn.execute("UPDATE audit_log SET outcome='x' WHERE seq=2")
    r = client.get("/audit/export?format=csv", headers=headers(auth_headers, role="admin"))
    rows = _rows(r.content)
    assert [x[-1] for x in rows[1:]] == ["OK", "ALTERATO"]


def test_access_rules(settings: Settings, auth_headers: dict[str, str]) -> None:
    client = _sent(settings, auth_headers)
    url = "/audit/export?format=csv"
    assert client.get(url, headers=headers(auth_headers)).status_code == 403
    wrong = headers(auth_headers, role="admin")
    wrong["Authorization"] = "Bearer " + "x" * 40
    assert client.get(url, headers=wrong).status_code == 401
    assert (
        client.get(
            "/audit/export?format=xml", headers=headers(auth_headers, role="admin")
        ).status_code
        == 422
    )
    assert (
        client.get("/audit/export", headers=headers(auth_headers, role="admin")).status_code == 422
    )


@pytest.mark.parametrize("cell", ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"])
def test_formulas_are_neutralized(cell: str) -> None:
    assert neutralize(cell) == "'" + cell
    assert neutralize("ok") == "ok"


def test_formula_in_a_user_name_is_neutralized_in_the_file(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _ = make_app(settings, FakeAnonymizer({}), FakeLiteLLM())
    conn = client.app.state.store.db.connection  # type: ignore[attr-defined]
    client.app.state.audit.append(  # type: ignore[attr-defined]
        conn,
        AuditRecord(
            event="send",
            user_id="u",
            user_name="=HYPERLINK(1)",
            chat_id="c",
            draft_id="d",
            provider="p",
            model="m",
            payload_sha256="h",
            entity_counts={},
            manual_added=0,
            manual_removed=0,
            outcome="pending",
            sent_text='{"messages":[]}',
        ),  # fmt: skip
        ts=1.0,
    )
    r = client.get("/audit/export?format=csv", headers=headers(auth_headers, role="admin"))
    assert _rows(r.content)[1][1].startswith("'=HYPERLINK")


def test_export_logs_only_a_count(
    settings: Settings, auth_headers: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    client = _sent(settings, auth_headers, f"{NAME} {marker}")
    client.get("/audit/export?format=csv", headers=headers(auth_headers, role="admin"))
    out = capsys.readouterr().out
    assert '"audit_export"' in out and '"count": 2' in out
    for value in (marker, NAME, CF):
        if value in out:
            pytest.fail("contenuto nei log")


def test_damaged_blob_does_not_break_the_export(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client = _sent(settings, auth_headers)
    conn = client.app.state.store.db.connection  # type: ignore[attr-defined]
    conn.execute("DROP TRIGGER audit_log_no_update")
    blob = bytearray(conn.execute("SELECT sent_text_enc FROM audit_log WHERE seq=1").fetchone()[0])
    blob[-1] ^= 1
    conn.execute("UPDATE audit_log SET sent_text_enc=? WHERE seq=1", (bytes(blob),))
    r = client.get("/audit/export?format=csv", headers=headers(auth_headers, role="admin"))
    assert r.status_code == 200
    rows = _rows(r.content)
    assert [x[-1] for x in rows[1:]] == ["ALTERATO", "ALTERATO"]
    assert "[non decifrabile]" in rows[1][12]

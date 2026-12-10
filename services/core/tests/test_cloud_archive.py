"""`archivio-cloud-anonimizzato` (plan 009, step 12; D10-D13, INV-1, INV-4, INV-11).

Archive passages travel through the existing cloud path: one anonymizer call with the question,
draft, preview, approval. The sources (paths) stay local: encrypted with the draft, shown in the
preview legend, never in the payload. Synthetic texts only.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeAnonymizer, FakeLiteLLM, FakeRetrieval, HostRouter, make_passage
from fastapi.testclient import TestClient
from helpers_cloud import NAME, headers, make_app

from llw_core.cloud.drafts import CONTEXT_HEADER, SEPARATOR
from llw_core.cloud.preview import encode_cell
from llw_core.cloud.prompt import CLOUD_ARCHIVE_SYSTEM_PROMPT, CLOUD_SYSTEM_PROMPT
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.citations import contains_marker
from llw_core.rag.errors import SearchFailedError
from llw_core.rag.retrieve import RetrievalResult
from llw_core.settings import Settings

MODEL = "archivio-cloud-anonimizzato"
PATH1, PATH2 = "Rossi/2026-014/atto1.pdf", "Bianchi/2026-021/verbale.docx"
P1 = make_passage("S1", f"Il sig. {NAME} ha versato mille euro.", rel_path=PATH1)
P2 = make_passage(
    "S2", "Seconda parte senza nomi.", rel_path=PATH2, file_type="docx", page_start=None,
    page_end=None, section_title="Premesse", paragraph=4, paragraph_end=5,
)  # fmt: skip
OK = RetrievalResult("ok", [P1, P2], 2, 1, 14)
NOT_FOUND = RetrievalResult("not_found", [], 2, 0, 9)
PATH_PARTS = ("Rossi", "Bianchi", "2026-014", "2026-021", "atto1", "verbale", ".pdf", ".docx")


@pytest.fixture
def settings(secrets_dir: Path) -> Settings:
    """The core settings with a list of enabled practices that covers the test archive (D18)."""
    enabled = secrets_dir / "pratiche.txt"
    enabled.write_text("Rossi\nBianchi\n", encoding="utf-8")
    return Settings(  # type: ignore[call-arg]
        _secrets_dir=secrets_dir,
        audit_db_key_file=secrets_dir / "audit_db_key",
        core_db_path=secrets_dir / "llw.db",
        cloud_archive_allowlist_file=enabled,
    )


def body(
    text: str = "quanto ha versato?", stream: bool = False, model: str = MODEL
) -> dict[str, Any]:
    return {"model": model, "stream": stream, "messages": [{"role": "user", "content": text}]}


def build(
    settings: Settings,
    retrieval: FakeRetrieval,
    lite: FakeLiteLLM | None = None,
    values: dict[str, str] | None = None,
) -> tuple[TestClient, HostRouter, FakeAnonymizer, FakeLiteLLM]:
    anon = FakeAnonymizer(values if values is not None else {NAME: "PERSONA"})
    fake = lite or FakeLiteLLM("Versato [S1] da [PERSONA_1] e [S2]; inventato [S9].")
    client, router = make_app(settings, anon, fake, retrieval=retrieval)
    return client, router, anon, fake


def conn(client: TestClient) -> Any:
    return client.app.state.store.db.connection  # type: ignore[attr-defined]


def current(client: TestClient, auth: dict[str, str], **kw: Any) -> dict[str, Any]:
    r = client.get("/drafts/current", headers=headers(auth, **kw))
    assert r.status_code == 200
    data: dict[str, Any] = r.json()
    return data


# --- the model ----------------------------------------------------------------------------------


def test_the_archive_model_is_listed_and_studio_cloud_does_not_search(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    retrieval = FakeRetrieval(OK)
    client, _, _, _ = build(settings, retrieval)
    listed = client.get("/v1/models", headers=auth_headers).json()["data"]
    assert MODEL in [m["id"] for m in listed]
    r = client.post(
        "/v1/chat/completions",
        json=body(f"Scrivi a {NAME}", model="studio-cloud-anonimizzato"),
        headers=headers(auth_headers),
    )
    assert r.status_code == 200
    assert retrieval.calls == []  # no archive unless the user asks for it (D10)
    messages = current(client, auth_headers)["pseudonymized_messages"]
    assert messages[0]["content"] == CLOUD_SYSTEM_PROMPT and len(messages) == 2


# --- payload and preview ------------------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True])
def test_the_payload_has_labels_and_pseudonymized_text_but_no_source(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    client, router, anon, _ = build(settings, FakeRetrieval(OK))
    r = client.post("/v1/chat/completions", json=body(stream=stream), headers=headers(auth_headers))
    assert r.status_code == 200 and router.count("litellm") == 0
    assert len(anon.requests) == 1  # question and passages in ONE call
    draft = current(client, auth_headers)
    messages = draft["pseudonymized_messages"]
    assert messages[0] == {"role": "system", "content": CLOUD_ARCHIVE_SYSTEM_PROMPT}
    assert messages[1]["role"] == "system"
    assert messages[1]["content"] == (
        CONTEXT_HEADER
        + "[S1]\nIl sig. [PERSONA_1] ha versato mille euro.\n\n[S2]\nSeconda parte senza nomi."
    )
    assert messages[-1] == {"role": "user", "content": "quanto ha versato?"}
    payload = json.dumps(messages, ensure_ascii=False)
    for forbidden in (NAME, *PATH_PARTS, "cliente", "fascicolo"):
        assert forbidden not in payload


def test_the_preview_shows_a_local_legend_of_the_sources_outside_the_payload(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, _, _ = build(settings, FakeRetrieval(OK))
    first = client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    # the preview escapes Markdown punctuation with backslashes: compare the unescaped text
    text = first.json()["choices"][0]["message"]["content"].replace("\\", "")
    assert f"S1 → {PATH1}, pag. 3" in text
    assert f"S2 → {PATH2}, sezione «Premesse», parr. 4-5" in text
    # Same texts, other file names: the fingerprint (payload hash) does not change.
    other = FakeRetrieval(
        RetrievalResult(
            "ok",
            [make_passage("S1", P1.text, rel_path="Altro/F/x.pdf"), make_passage("S2", P2.text)],
            2,
            1,
            5,
        )  # fmt: skip
    )
    client2, _, _, _ = build(settings, other)
    sha1 = current(client, auth_headers)["payload_sha256"]
    client2.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    assert current(client2, auth_headers)["payload_sha256"] == sha1


def test_the_sources_are_encrypted_in_the_database_and_purged_with_the_payload(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, _, _ = build(settings, FakeRetrieval(OK))
    client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    raw = conn(client).execute("SELECT sources_enc FROM drafts").fetchone()[0]
    assert isinstance(raw, bytes) and PATH1.encode() not in raw and b"atto1" not in raw
    store = client.app.state.store  # type: ignore[attr-defined]
    import asyncio

    asyncio.run(store.purge_unapproved(10**12, 1.0))
    row = conn(client).execute("SELECT payload_enc, sources_enc FROM drafts").fetchone()
    assert row == (None, None)


# --- no archive context, no draft ----------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True])
def test_not_found_creates_no_draft_and_sends_nothing(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    client, router, anon, _ = build(settings, FakeRetrieval(NOT_FOUND))
    r = client.post("/v1/chat/completions", json=body(stream=stream), headers=headers(auth_headers))
    assert r.status_code == 200 and "non ho trovato nulla di pertinente" in r.text
    assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert anon.requests == [] and router.count("litellm") == 0


@pytest.mark.parametrize("stream", [False, True])
def test_a_retrieval_failure_creates_no_draft_and_sends_nothing(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    client, router, anon, _ = build(settings, FakeRetrieval(OK, error=SearchFailedError()))
    r = client.post("/v1/chat/completions", json=body(stream=stream), headers=headers(auth_headers))
    assert r.status_code == 503 and r.json()["error"]["code"] == "rag_search_failed"
    assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert anon.requests == [] and router.count("litellm") == 0


def test_filters_are_read_from_the_message_and_do_not_reach_the_payload(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    retrieval = FakeRetrieval(OK)
    client, _, _, _ = build(settings, retrieval)
    r = client.post(
        "/v1/chat/completions",
        json=body("[cliente=Rossi] [data=1] quanto ha versato?"),
        headers=headers(auth_headers),
    )
    assert retrieval.calls[0][1:] == ("[data=1] quanto ha versato?", {"cliente": "Rossi"})
    assert "Filtro non riconosciuto" in r.json()["choices"][0]["message"]["content"]
    last = current(client, auth_headers)["pseudonymized_messages"][-1]["content"]
    assert last == "[data=1] quanto ha versato?" and "Rossi" not in last


@pytest.mark.parametrize("text", [f"riga{SEPARATOR}riga"])
def test_a_passage_with_the_separator_is_blocked(
    settings: Settings, auth_headers: dict[str, str], text: str
) -> None:
    hostile = RetrievalResult("ok", [make_passage("S1", text)], 1, 0, 3)
    client, router, anon, _ = build(settings, FakeRetrieval(hostile))
    r = client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    assert r.status_code == 503 and r.json()["error"]["code"] == "anon_blocked"
    assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0
    assert router.count("litellm") == 0 and anon.requests == []


def test_a_question_with_a_label_is_neutralized_not_blocked(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, router, _, _ = build(settings, FakeRetrieval(OK))
    r = client.post(
        "/v1/chat/completions", json=body("dimmi di [S1]"), headers=headers(auth_headers)
    )
    assert r.status_code == 200 and router.count("litellm") == 0
    last = current(client, auth_headers)["pseudonymized_messages"][-1]["content"]
    assert last == "dimmi di (S1)"


# --- approval -----------------------------------------------------------------------------------


def approve(client: TestClient, auth: dict[str, str], draft: dict[str, Any]) -> Any:
    return client.post(
        f"/drafts/{draft['draft_id']}/approve",
        json={"draft_sha256": draft["payload_sha256"]},
        headers=headers(auth),
    )


def test_approval_reidentifies_then_resolves_citations_with_the_saved_sources(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, router, _, lite = build(settings, FakeRetrieval(OK))
    client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    draft = current(client, auth_headers)
    r = approve(client, auth_headers, draft)
    assert r.status_code == 200
    content = r.json()["content"]
    answer, _, rest = content.partition("\n\nFonti verificate dal sistema:\n")
    assert answer == f"Versato [1] da {NAME} e [2]; inventato ."
    rows = rest.split("\n\n")[0].splitlines()
    assert rows == [
        f"[1] {PATH1}, pag. 3",
        f"[2] {PATH2}, sezione «Premesse», parr. 4-5",
    ]
    assert "1 citazione non verificabile è stata rimossa." in rest
    # litellm got the approved payload: pseudonyms and labels, no names and no sources
    sent = lite.requests[0].content.decode()
    assert router.count("litellm") == 1 and "[S1]" in sent and "[PERSONA_1]" in sent
    for forbidden in (NAME, *PATH_PARTS):
        assert forbidden not in sent
    # the stored assistant turn has no `[Sn]` (the next question has its own passages)
    turns = conn(client).execute("SELECT COUNT(*) FROM turns").fetchone()[0]
    assert turns == 2
    import asyncio

    store = client.app.state.store  # type: ignore[attr-defined]
    conversation = asyncio.run(store.conversation("chat-1", "u-test"))
    stored = asyncio.run(store.turns(conversation.id))
    assert stored[1][0] == "assistant" and "[S" not in stored[1][1]
    assert "[PERSONA_1]" in stored[1][1]  # still pseudonymized


def test_an_answer_without_valid_citations_gets_the_warning(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, _, _ = build(settings, FakeRetrieval(OK), FakeLiteLLM("Risposta [S9] soltanto."))
    client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    r = approve(client, auth_headers, current(client, auth_headers))
    content = r.json()["content"]
    assert "La risposta non contiene citazioni verificabili" in content
    assert "Fonti" not in content


def test_a_draft_without_sources_does_not_touch_the_answer(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, _, _ = build(settings, FakeRetrieval(OK), FakeLiteLLM("Ecco [S1] per [PERSONA_1]"))
    client.post(
        "/v1/chat/completions",
        json=body(f"Scrivi a {NAME}", model="studio-cloud-anonimizzato"),
        headers=headers(auth_headers),
    )
    r = approve(client, auth_headers, current(client, auth_headers))
    assert r.json()["content"] == f"Ecco [S1] per {NAME}"


@pytest.mark.parametrize(
    "text",
    ["vedi [S1, S3] qui", "vedi [2-3]", "vedi [^3]", "vedi ［3］", "vedi [3\u00ad]", "\\[3\\]"],
)
def test_every_citation_marker_form_in_a_passage_is_neutralized_before_the_anonymizer(
    settings: Settings, auth_headers: dict[str, str], text: str
) -> None:
    hostile = RetrievalResult("ok", [make_passage("S1", text)], 1, 0, 3)
    client, router, anon, _ = build(settings, FakeRetrieval(hostile))
    r = client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    assert r.status_code == 200
    sent = anon.requests[0].content.decode()
    assert not contains_marker(json.loads(sent)["text"])  # the anonymizer never sees a marker
    payload = json.dumps(current(client, auth_headers)["pseudonymized_messages"])
    assert "[S1]" in payload  # the label added after the anonymizer is intact


def test_a_draft_with_numbers_in_brackets_in_the_question_and_a_passage_is_created(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    hostile = RetrievalResult(
        "ok",
        [make_passage("S1", f"Il sig. {NAME} cita [3] e la causa [2020]."), P2],
        2, 1, 5,
    )  # fmt: skip
    client, router, _, _ = build(settings, FakeRetrieval(hostile))
    r = client.post(
        "/v1/chat/completions", json=body("che cosa dice [3]?"), headers=headers(auth_headers)
    )
    preview = r.json()["choices"][0]["message"]["content"].replace("\\", "")  # Markdown escapes
    assert (
        r.status_code == 200 and "(3)" in preview and "(2020)" in preview and "[3]" not in preview
    )
    draft = current(client, auth_headers)
    payload = json.dumps(draft["pseudonymized_messages"], ensure_ascii=False)
    assert "(3)" in payload and "(2020)" in payload and "[3]" not in payload
    assert "[S1]" in payload and "[S2]" in payload and "[PERSONA_1]" in payload
    assert NAME not in payload
    assert approve(client, auth_headers, draft).status_code == 200  # the hash is coherent
    assert router.count("litellm") == 1


def test_if_a_marker_survives_the_neutralization_the_draft_fails_closed(
    settings: Settings, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("llw_core.cloud.drafts.neutralize_markers", lambda text: text)
    hostile = RetrievalResult("ok", [make_passage("S1", "vedi [3]")], 1, 0, 3)
    client, router, anon, _ = build(settings, FakeRetrieval(hostile))
    r = client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    assert r.status_code == 503 and r.json()["error"]["code"] == "anon_blocked"
    assert router.count("litellm") == 0 and anon.requests == []


def test_a_very_long_question_is_refused_before_any_scan_or_retrieval(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    retrieval = FakeRetrieval(OK)
    client, router, anon, _ = build(settings, retrieval)
    r = client.post("/v1/chat/completions", json=body("[" * 20_001), headers=headers(auth_headers))
    assert r.status_code == 413 and r.json()["error"]["code"] == "anon_text_too_large"
    assert retrieval.calls == [] and anon.requests == [] and router.count("litellm") == 0


def test_an_archive_draft_with_an_empty_or_unreadable_snapshot_is_always_filtered(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    for snapshot in ("[]", "not json"):
        client, _, _, _ = build(settings, FakeRetrieval(OK), FakeLiteLLM("Ecco [S1] e [2-3]."))
        client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
        draft = current(client, auth_headers)
        store = client.app.state.store  # type: ignore[attr-defined]
        blob = store._enc(snapshot, "drafts", "sources_enc", draft["draft_id"])
        conn(client).execute(
            "UPDATE drafts SET sources_enc = ? WHERE id = ?", (blob, draft["draft_id"])
        )
        conn(client).commit()
        content = approve(client, auth_headers, draft).json()["content"]
        assert "[S1]" not in content and "[2-3]" not in content, snapshot
        assert (
            "Fonti" not in content and "2 citazioni non verificabili sono state rimosse" in content
        )


# --- practice, ambiguity and the list of the practices enabled (plan 010, step 8) ----------------

CATALOG = FolderCatalog.from_paths(
    [
        (1, "Rossi/2026-014/atto1.pdf"),
        (2, "Bianchi/2026-021/verbale.docx"),
        (3, "Verdi Anna/2026-030/a.pdf"),
        (4, "Verdi Luigi/2026-031/b.pdf"),
    ]
)
BLOCKED = "Nessuna pratica è abilitata all'invio al cloud"


def header_of(path: str) -> str:
    return f"**Pratica in uso:** {encode_cell(path)} (sottocartelle comprese)"


def with_list(settings: Settings, tmp_path: Path, text: str | None) -> Settings:
    path = tmp_path / "enabled" / "pratiche.txt"
    path.parent.mkdir(exist_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return settings.model_copy(update={"cloud_archive_allowlist_file": path})


def text_of(r: Any) -> str:
    return str(r.json()["choices"][0]["message"]["content"])


def test_a_practice_in_the_question_narrows_the_search_and_heads_the_preview(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client, router, _, _ = build(settings, retrieval)
    r = client.post(
        "/v1/chat/completions", json=body("quanto ha versato Rossi?"), headers=headers(auth_headers)
    )
    assert text_of(r).startswith(header_of("Rossi") + "\n\n")
    scope = retrieval.scopes[0]
    assert scope is not None and scope.rel_prefix == "Rossi" and scope.established
    assert scope.rel_prefixes_any == ("Rossi", "Bianchi")  # the list is always in the query
    payload = json.dumps(current(client, auth_headers)["pseudonymized_messages"])
    # the words of the question are the user's own text; the header and the path are not
    assert "Pratica in uso" not in payload and "sottocartelle" not in payload
    assert "2026-014" not in payload and router.count("litellm") == 0


def test_the_header_is_outside_the_payload_and_the_fingerprint(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    a_client, _, _, _ = build(settings, FakeRetrieval(OK, catalog=CATALOG))
    a_client.post("/v1/chat/completions", json=body("pratica Rossi"), headers=headers(auth_headers))
    first = current(a_client, auth_headers)
    b_client, _, _, _ = build(settings, FakeRetrieval(OK, catalog=CATALOG))
    b_client.post(
        "/v1/chat/completions", json=body("pratica Bianchi"), headers=headers(auth_headers)
    )
    second = current(b_client, auth_headers)
    # same question text after the practice words is not the same text, but the header alone
    # must never change the fingerprint: compare with the same question and a reset instead.
    c_client, _, _, _ = build(settings, FakeRetrieval(OK, catalog=CATALOG))
    c_client.post("/v1/chat/completions", json=body("pratica Rossi"), headers=headers(auth_headers))
    assert current(c_client, auth_headers)["payload_sha256"] == first["payload_sha256"]
    view = a_client.get(f"/drafts/{first['draft_id']}", headers=headers(auth_headers)).json()
    assert header_of("Rossi").replace("\\", "") in view["preview_markdown"].replace("\\", "")
    assert second["payload_sha256"] != first["payload_sha256"]


def test_the_header_is_not_in_the_saved_turns_nor_in_the_next_payload(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    client, _, _, _ = build(settings, FakeRetrieval(OK, catalog=CATALOG))
    client.post("/v1/chat/completions", json=body("pratica Rossi"), headers=headers(auth_headers))
    assert approve(client, auth_headers, current(client, auth_headers)).status_code == 200
    stored = conn(client).execute("SELECT COUNT(*) FROM turns").fetchone()[0]
    assert stored == 2
    history = [
        {"role": "assistant", "content": header_of("Rossi") + "\n\nRisposta."},
    ]
    client.post(
        "/v1/chat/completions",
        json={
            **body("e il termine?"),
            "messages": [*history, {"role": "user", "content": "e il termine?"}],
        },
        headers=headers(auth_headers),
    )
    payload = json.dumps(current(client, auth_headers)["pseudonymized_messages"])
    assert "Pratica in uso" not in payload and "sottocartelle" not in payload


@pytest.mark.parametrize("stream", [False, True])
def test_ambiguity_gives_a_local_list_and_no_draft_nor_anonymizer_call(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client, router, anon, _ = build(settings, retrieval)
    r = client.post(
        "/v1/chat/completions",
        json=body("pratica Verdi", stream=stream),
        headers=headers(auth_headers),
    )
    assert "\n1. Verdi Anna\n2. Verdi Luigi" in r.text.replace("\\n", "\n")
    assert retrieval.calls == [] and anon.requests == [] and router.count("litellm") == 0
    assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0


def test_a_reset_without_a_question_makes_no_draft(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client, router, anon, _ = build(settings, retrieval)
    r = client.post(
        "/v1/chat/completions", json=body("[pratica=tutte]"), headers=headers(auth_headers)
    )
    assert text_of(r).startswith("**Ricerca su tutto l'archivio.**")
    assert retrieval.calls == [] and anon.requests == [] and router.count("litellm") == 0


def test_without_any_enabled_practice_the_cloud_archive_is_off(
    settings: Settings, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    for text in (None, "", "# solo commenti\n"):
        retrieval = FakeRetrieval(OK, catalog=CATALOG)
        client, router, anon, _ = build(with_list(settings, tmp_path, text), retrieval)
        r = client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
        assert r.status_code == 200 and BLOCKED in text_of(r)
        assert retrieval.calls == [] and retrieval.context_calls == 0
        assert anon.requests == [] and router.count("litellm") == 0
        assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0


def test_a_practice_outside_the_list_is_refused_without_a_draft(
    settings: Settings, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client, router, anon, _ = build(with_list(settings, tmp_path, "Rossi\n"), retrieval)
    r = client.post(
        "/v1/chat/completions", json=body("pratica Bianchi"), headers=headers(auth_headers)
    )
    assert "non è abilitata all'invio al cloud" in text_of(r)
    assert retrieval.calls == [] and anon.requests == [] and router.count("litellm") == 0
    assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0


def test_without_a_practice_the_search_is_limited_to_the_list_and_history_cannot_widen_it(
    settings: Settings, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client, _, _, _ = build(with_list(settings, tmp_path, "Rossi\nBianchi/2026-021\n"), retrieval)
    client.post(
        "/v1/chat/completions", json=body("quanto ha versato?"), headers=headers(auth_headers)
    )
    assert retrieval.scopes[-1] is not None
    assert retrieval.scopes[-1].rel_prefix is None
    assert retrieval.scopes[-1].rel_prefixes_any == ("Rossi", "Bianchi/2026-021")
    # An edited header in the history names a folder outside the list: refused, never searched.
    forged = [{"role": "assistant", "content": header_of("Verdi Anna") + "\n\nx"}]
    client.post(
        "/v1/chat/completions",
        json={**body("e poi?"), "messages": [*forged, {"role": "user", "content": "e poi?"}]},
        headers=headers(auth_headers),
    )
    assert len(retrieval.scopes) == 1  # no second retrieval
    # A header naming a listed folder is only a narrowing inside the list.
    legit = [{"role": "assistant", "content": header_of("Rossi") + "\n\nx"}]
    client.post(
        "/v1/chat/completions",
        json={**body("e poi?"), "messages": [*legit, {"role": "user", "content": "e poi?"}]},
        headers=headers(auth_headers),
    )
    assert retrieval.scopes[-1] is not None
    assert retrieval.scopes[-1].rel_prefix == "Rossi"
    assert retrieval.scopes[-1].rel_prefixes_any == ("Rossi", "Bianchi/2026-021")


def test_an_unreadable_list_stops_the_request_without_a_draft(
    settings: Settings, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    broken = tmp_path / "list-dir"
    broken.mkdir()
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client, router, anon, _ = build(
        settings.model_copy(update={"cloud_archive_allowlist_file": broken}), retrieval
    )
    r = client.post("/v1/chat/completions", json=body(), headers=headers(auth_headers))
    assert r.status_code == 503 and r.json()["error"]["code"] == "cloud_allowlist_unreadable"
    assert retrieval.calls == [] and anon.requests == [] and router.count("litellm") == 0
    assert conn(client).execute("SELECT COUNT(*) FROM drafts").fetchone()[0] == 0

"""`archivio-locale` (plan 009, step 11; F-43..F-47, INV-9, D5, D13).

The retriever is replaced by a double that returns a fixed result; the real index is covered by
``tests/integration/test_citations.py``. Synthetic texts only.
"""

import asyncio
import io
import json
import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from typing import Any, cast

import httpx
import pytest
from fakes import FakeOllama, FakeRetrieval, make_passage
from fastapi.testclient import TestClient

from llw_core.auth import UserContext
from llw_core.chat import archive
from llw_core.chat.schemas import ChatCompletionRequest, ChatMessage
from llw_core.cloud.preview import encode_cell
from llw_core.llm.ollama import OllamaChunk
from llw_core.logging_json import JsonFormatter
from llw_core.main import create_app
from llw_core.rag.archive_prompt import (
    ARCHIVE_SYSTEM_PROMPT,
    QUESTION_REMINDER,
    build_context_message,
)
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.errors import (
    EmbedModelNotReadyError,
    IndexNotReadyError,
    IndexUnavailableError,
    RetrievalUnavailableError,
    SearchFailedError,
)
from llw_core.rag.query_filters import EMPTY_QUESTION_MESSAGE, WARNING_UNKNOWN_FILTER
from llw_core.rag.retrieve import RetrievalResult
from llw_core.settings import Settings

NOT_FOUND_TEXT = "Nell'archivio non ho trovato nulla di pertinente a questa domanda."
ALL = "**Ricerca su tutto l'archivio.**\n\n"  # header of every answer without a practice (D9)


passage = make_passage


PASSAGES = [passage("S1", "Il canone mensile e di mille euro."), passage("S2", "Altro brano.")]
OK = RetrievalResult("ok", PASSAGES, 2, 1, 12)
NOT_FOUND = RetrievalResult("not_found", [], 2, 0, 9)


def generating(fragments: list[str]) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not body["stream"]:
            return httpx.Response(
                200,
                json={
                    "message": {"content": "".join(fragments)}, "done": True,
                    "done_reason": "stop", "prompt_eval_count": 30, "eval_count": 8,
                },
            )  # fmt: skip
        lines = [{"message": {"content": f}, "done": False} for f in fragments]
        lines.append(
            {
                "message": {"content": ""},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 30,
                "eval_count": 8,
            }  # fmt: skip
        )
        return httpx.Response(
            200, content=("\n".join(json.dumps(x) for x in lines) + "\n").encode()
        )

    return handler


def build(
    settings: Settings, fake: FakeOllama, retrieval: FakeRetrieval | None = None
) -> TestClient:
    return TestClient(
        create_app(
            settings, fake.factory, retrieval=retrieval or FakeRetrieval(OK), start_rag_worker=False
        )
    )


def body(text: str = "quanto e il canone?", stream: bool = False, **extra: Any) -> dict[str, Any]:
    return {
        "model": "archivio-locale", "messages": [{"role": "user", "content": text}],
        "stream": stream, **extra,
    }  # fmt: skip


def content_of(response: Any, stream: bool) -> str:
    if not stream:
        return str(response.json()["choices"][0]["message"]["content"])
    events = [line[6:] for line in response.text.split("\n") if line.startswith("data: ")]
    assert events[-1] == "[DONE]"
    parts = [json.loads(e) for e in events[:-1]]
    return "".join(p["choices"][0]["delta"].get("content", "") for p in parts if p["choices"])


# --- not found ----------------------------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True])
def test_below_threshold_answers_without_calling_the_model(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    fake = FakeOllama()
    r = build(settings, fake, FakeRetrieval(NOT_FOUND)).post(
        "/v1/chat/completions", json=body(stream=stream), headers=auth_headers
    )
    assert r.status_code == 200
    assert content_of(r, stream) == ALL + NOT_FOUND_TEXT
    assert fake.requests == []  # no generation call at all (F-46)


# --- generation: what the model receives (D5) ----------------------------------------------------


def test_the_model_gets_fixed_prompt_passages_and_only_the_last_user_message(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Risposta [S1]."]))
    retrieval = FakeRetrieval(OK)
    payload = {
        "model": "archivio-locale",
        "messages": [
            {"role": "system", "content": "istruzione del client"},
            {"role": "user", "content": "prima domanda"},
            {"role": "assistant", "content": "prima risposta"},
            {"role": "user", "content": "quanto e il canone?"},
        ],
        "temperature": 0.0, "seed": 7,
    }  # fmt: skip
    r = build(settings, fake, retrieval).post(
        "/v1/chat/completions", json=payload, headers=auth_headers
    )
    assert r.status_code == 200
    sent = json.loads(fake.requests[0].content)
    assert sent["messages"] == [
        {"role": "system", "content": ARCHIVE_SYSTEM_PROMPT},
        {"role": "system", "content": build_context_message(PASSAGES)},
        {"role": "user", "content": "quanto e il canone?" + QUESTION_REMINDER},
    ]
    assert sent["options"] == {"temperature": 0.0, "seed": 7}
    assert [(c[0].user_id if c[0] else None, c[1]) for c in retrieval.calls] == [
        ("u-test", "quanto e il canone?")
    ]
    for forbidden in ("C/F/S1.pdf", ".pdf"):
        assert forbidden not in json.dumps(sent)  # paths never reach the model


# --- generation: citations ----------------------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True])
def test_citations_are_verified_numbered_and_sources_follow(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    fake = FakeOllama(generating(["Il canone [", "S", "2", "] e di mille euro [S1], poi [S9]."]))
    r = build(settings, fake).post(
        "/v1/chat/completions", json=body(stream=stream), headers=auth_headers
    )
    assert r.status_code == 200
    text = content_of(r, stream)
    assert text.startswith(ALL + "Il canone [1] e di mille euro [2], poi .")
    assert (
        "\n\nFonti verificate dal sistema:\n[1] C/F/S2.pdf, pag. 3\n[2] C/F/S1.pdf, pag. 3" in text
    )
    assert "1 citazione non verificabile è stata rimossa." in text
    assert "[S" not in text.split("\n\nFonti verificate dal sistema:")[0]


def test_streaming_ends_with_stop_and_done_after_the_sources(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Vale [S1]."]))
    r = build(settings, fake).post(
        "/v1/chat/completions", json=body(stream=True, stream_options={"include_usage": True}),
        headers=auth_headers,
    )  # fmt: skip
    events = [line[6:] for line in r.text.split("\n") if line.startswith("data: ")]
    chunks = [json.loads(e) for e in events[:-1]]
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert chunks[-1]["usage"]["prompt_tokens"] == 30
    texts = [c["choices"][0]["delta"].get("content", "") for c in chunks if c["choices"]]
    assert "Fonti" in "".join(texts[-3:])  # the tail arrives before the final chunk


def test_without_valid_citations_there_is_a_warning(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Risposta senza riferimenti."]))
    r = build(settings, fake).post("/v1/chat/completions", json=body(), headers=auth_headers)
    assert "La risposta non contiene citazioni verificabili" in content_of(r, False)


# --- filters (F-47) -----------------------------------------------------------------------------


def test_filters_are_read_and_their_warnings_come_first(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Ok [S1]."]))
    retrieval = FakeRetrieval(OK)
    r = build(settings, fake, retrieval).post(
        "/v1/chat/completions",
        json=body("[cliente=Rossi] [data=2026] quanto e il canone?"), headers=auth_headers,
    )  # fmt: skip
    (_, question, filters) = retrieval.calls[0]
    assert filters == {"cliente": "Rossi"} and question == "[data=2026] quanto e il canone?"
    assert content_of(r, False).startswith(ALL + WARNING_UNKNOWN_FILTER)
    sent = json.loads(fake.requests[0].content)
    assert sent["messages"][-1] == {"role": "user", "content": question + QUESTION_REMINDER}


def test_only_filters_means_no_retrieval_and_no_model(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake, retrieval = FakeOllama(), FakeRetrieval(OK)
    r = build(settings, fake, retrieval).post(
        "/v1/chat/completions", json=body("[cliente=Rossi]"), headers=auth_headers
    )
    assert content_of(r, False) == ALL + EMPTY_QUESTION_MESSAGE
    assert retrieval.calls == [] and fake.requests == []


# --- failures (D13) -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "status", "code", "needle"),
    [
        (IndexUnavailableError(), 503, "rag_index_missing", "non è ancora stato indicizzato"),
        (IndexNotReadyError(), 503, "rag_index_busy", "in corso di aggiornamento"),
        (EmbedModelNotReadyError(), 503, "rag_embed_not_ready", "models-pull"),
        (RetrievalUnavailableError(), 503, "local_model_unavailable", "non è raggiungibile"),
        (SearchFailedError(), 503, "rag_search_failed", "ricerca nell'archivio"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("stream", [False, True])
def test_retrieval_failures_are_explicit_and_never_answer_from_memory(
    settings: Settings, auth_headers: dict[str, str], error: Exception, status: int, code: str,
    needle: str, stream: bool,
) -> None:  # fmt: skip
    fake = FakeOllama()
    r = build(settings, fake, FakeRetrieval(OK, error=error)).post(
        "/v1/chat/completions", json=body(stream=stream), headers=auth_headers
    )
    assert r.status_code == status
    assert r.json()["error"]["code"] == code and needle in r.json()["error"]["message"]
    assert fake.requests == []


def test_ollama_unreachable_is_the_existing_error(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("x")

    r = build(settings, FakeOllama(refuse)).post(
        "/v1/chat/completions", json=body(stream=True), headers=auth_headers
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "local_model_unavailable"


# --- logging (INV-5, D24) -----------------------------------------------------------------------


def _log_of(
    settings: Settings, auth_headers: dict[str, str], fake: FakeOllama, retrieval: FakeRetrieval,
    text: str, stream: bool,
) -> tuple[list[dict[str, Any]], str]:  # fmt: skip
    client = build(settings, fake, retrieval)  # create_app resets the root handlers
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)
    try:
        client.post("/v1/chat/completions", json=body(text, stream=stream), headers=auth_headers)
    finally:
        logging.getLogger().removeHandler(handler)
    events = [json.loads(x) for x in out.getvalue().splitlines() if x.startswith("{")]
    return [e for e in events if e["event"] == "chat_completion"], out.getvalue()


@pytest.mark.parametrize("stream", [False, True])
def test_chat_completion_log_has_counts_only(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    fake = FakeOllama(generating(["Risposta [S1] [S9]."]))
    events, raw = _log_of(
        settings, auth_headers, fake, FakeRetrieval(OK), f"[cliente={marker}] {marker}", stream
    )
    if marker in raw:
        pytest.fail("question or filter value in the log")
    (event,) = events
    assert event["model"] == "archivio-locale" and event["outcome"] == "ok"
    assert (event["count"], event["retrieval_ms"], event["filters"]) == (2, 12, 1)
    assert (event["citations_valid"], event["citations_removed"]) == (1, 1)
    assert {"citations_removed_numeric", "citations_removed_unknown", "citations_bare"} <= set(
        event
    )
    assert event["user_id"] == "u-test" and "duration_ms" in event


def test_not_found_and_error_outcomes_are_logged(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    events, _ = _log_of(
        settings, auth_headers, FakeOllama(), FakeRetrieval(NOT_FOUND), "domanda", False
    )
    assert [(e["outcome"], e["count"]) for e in events] == [("not_found", 0)]
    events, _ = _log_of(
        settings,
        auth_headers,
        FakeOllama(),
        FakeRetrieval(OK, error=SearchFailedError()),
        "d",
        False,
    )
    assert [e["outcome"] for e in events] == ["error"]
    assert events[0]["error_type"] == "rag_search_failed"


# --- disconnection ------------------------------------------------------------------------------


def test_closing_the_stream_closes_the_ollama_generator() -> None:
    closed: list[bool] = []

    async def upstream() -> AsyncGenerator[OllamaChunk]:
        try:
            yield OllamaChunk(content="a", done=False)
            yield OllamaChunk(content="b", done=False)
        finally:
            closed.append(True)

    req = ChatCompletionRequest(
        model="archivio-locale", messages=[ChatMessage(role="user", content="x")], stream=True
    )
    run = archive.Run(prefix="", passages=PASSAGES, retrieval_ms=1, filters=0, prompt_chars=1)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("core"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)

    async def go() -> None:
        gen = upstream()
        first = await anext(gen)
        body_ = cast(
            AsyncGenerator[bytes],
            archive._stream(req, UserContext(user_id="u-1"), gen, first, 0.0, 1.0, run),
        )
        async with aclosing(body_):
            await anext(body_)  # role chunk
            await anext(body_)  # first content chunk

    try:
        asyncio.run(go())
    finally:
        logging.getLogger().removeHandler(handler)
    assert closed == [True]
    events = [json.loads(x) for x in stream.getvalue().splitlines() if x.startswith("{")]
    assert [e["outcome"] for e in events if e["event"] == "chat_completion"] == [
        "client_disconnected"
    ]


# --- practice (plan 010, step 7; D2, D4, D5, D6, D9, D19) ---------------------------------------

CATALOG = FolderCatalog.from_paths(
    [
        (1, "Rossi Mario/Locazione/contratto.pdf"),
        (2, "Rossi Luigi/Altro/atto.pdf"),
        (3, "Verdi Anna/Sentenza/sentenza.pdf"),
    ]
)


def practice_body(
    text: str, history: list[dict[str, str]] | None = None, **extra: Any
) -> dict[str, Any]:
    messages = [*(history or []), {"role": "user", "content": text}]
    return {"model": "archivio-locale", "messages": messages, "stream": False, **extra}


def header_of(path: str) -> str:
    return f"**Pratica in uso:** {encode_cell(path)} (sottocartelle comprese)\n\n"


def test_a_practice_in_the_question_restricts_the_search_and_heads_the_answer(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Vale [S1]."]))
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    r = build(settings, fake, retrieval).post(
        "/v1/chat/completions",
        json=practice_body("canone della pratica Verdi"),
        headers=auth_headers,
    )
    text = content_of(r, False)
    assert text.startswith(header_of("Verdi Anna"))
    scope = retrieval.scopes[0]
    assert scope is not None and scope.rel_prefix == "Verdi Anna" and scope.established
    sent = json.loads(fake.requests[0].content)
    assert "pratica in uso" not in json.dumps(sent).lower()  # the header never reaches the model
    assert sent["messages"][-1]["content"] == "canone della pratica Verdi" + QUESTION_REMINDER


@pytest.mark.parametrize("stream", [False, True])
def test_every_kind_of_answer_has_the_header_first(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    client = build(
        settings, FakeOllama(generating(["Vale [S1]."])), FakeRetrieval(OK, catalog=CATALOG)
    )
    ok = client.post(
        "/v1/chat/completions",
        json=practice_body("pratica Verdi", stream=stream),
        headers=auth_headers,
    )
    assert content_of(ok, stream).startswith(header_of("Verdi Anna"))
    empty = build(settings, FakeOllama(), FakeRetrieval(OK, catalog=CATALOG)).post(
        "/v1/chat/completions",
        json=practice_body("[pratica=Verdi]", stream=stream),
        headers=auth_headers,
    )
    assert content_of(empty, stream) == header_of("Verdi Anna") + EMPTY_QUESTION_MESSAGE
    nf = build(settings, FakeOllama(), FakeRetrieval(NOT_FOUND, catalog=CATALOG)).post(
        "/v1/chat/completions",
        json=practice_body("pratica Verdi", stream=stream),
        headers=auth_headers,
    )
    assert content_of(nf, stream) == header_of("Verdi Anna") + NOT_FOUND_TEXT


def test_an_empty_practice_has_its_own_message(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    empty = RetrievalResult("not_found", [], 0, 0, 3, reason="empty_practice")
    r = build(settings, FakeOllama(), FakeRetrieval(empty, catalog=CATALOG)).post(
        "/v1/chat/completions", json=practice_body("pratica Verdi"), headers=auth_headers
    )
    assert content_of(r, False) == header_of("Verdi Anna") + archive.EMPTY_PRACTICE_TEXT


@pytest.mark.parametrize("stream", [False, True])
def test_ambiguity_gives_a_numbered_list_and_calls_neither_embedding_nor_model(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    fake, retrieval = FakeOllama(), FakeRetrieval(OK, catalog=CATALOG)
    r = build(settings, fake, retrieval).post(
        "/v1/chat/completions",
        json=practice_body("pratica Rossi", stream=stream),
        headers=auth_headers,
    )
    text = content_of(r, stream)
    assert text.startswith("**Più pratiche corrispondono alla domanda")
    assert "\n1. Rossi Luigi\n2. Rossi Mario" in text
    assert retrieval.calls == [] and fake.requests == []


def test_choosing_by_number_searches_the_chosen_subtree(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Vale [S1]."]))
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client = build(settings, fake, retrieval)
    first = content_of(
        client.post(
            "/v1/chat/completions", json=practice_body("pratica Rossi"), headers=auth_headers
        ),
        False,
    )
    history = [
        {"role": "user", "content": "pratica Rossi"},
        {"role": "assistant", "content": first},
    ]
    r = client.post("/v1/chat/completions", json=practice_body("2", history), headers=auth_headers)
    assert content_of(r, False).startswith(header_of("Rossi Mario"))
    scope = retrieval.scopes[0]
    assert scope is not None and scope.rel_prefix == "Rossi Mario"
    assert retrieval.calls[0][1] == "2"


def test_the_practice_is_inherited_from_the_history_and_reset_clears_it(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama(generating(["Vale [S1]."]))
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    client = build(settings, fake, retrieval)
    history = [
        {"role": "user", "content": "pratica Verdi"},
        {"role": "assistant", "content": header_of("Verdi Anna") + "Risposta."},
    ]
    r = client.post(
        "/v1/chat/completions", json=practice_body("e il termine?", history), headers=auth_headers
    )
    assert content_of(r, False).startswith(header_of("Verdi Anna"))
    assert retrieval.scopes[-1] is not None and retrieval.scopes[-1].rel_prefix == "Verdi Anna"
    r = client.post(
        "/v1/chat/completions",
        json=practice_body("e il termine in tutto l'archivio?", history),
        headers=auth_headers,
    )
    assert content_of(r, False).startswith(ALL)
    assert retrieval.scopes[-1] is not None and retrieval.scopes[-1].rel_prefix is None


def test_explicit_practice_and_client_filter_combine(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    retrieval = FakeRetrieval(OK, catalog=CATALOG)
    build(settings, FakeOllama(generating(["Ok [S1]."])), retrieval).post(
        "/v1/chat/completions",
        json=practice_body("[pratica=Verdi] [cliente=Anna] canone"),
        headers=auth_headers,
    )
    (_, question, filters) = retrieval.calls[0]
    assert filters == {"cliente": "Anna"} and question == "canone"
    assert retrieval.scopes[0] is not None and retrieval.scopes[0].rel_prefix == "Verdi Anna"


def test_a_missing_index_is_the_existing_error_also_for_the_catalog(
    settings: Settings, auth_headers: dict[str, str]
) -> None:
    fake = FakeOllama()
    r = build(settings, fake, FakeRetrieval(OK, context_error=IndexUnavailableError())).post(
        "/v1/chat/completions", json=body(), headers=auth_headers
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "rag_index_missing"
    assert fake.requests == []


@pytest.mark.parametrize("stream", [False, True])
def test_practice_log_fields_are_enumerations_and_counts(
    settings: Settings, auth_headers: dict[str, str], stream: bool
) -> None:
    marker = f"MARKER-PII-{uuid.uuid4()}"
    catalog = FolderCatalog.from_paths([(1, f"{marker} Alfa/x.pdf"), (2, f"{marker} Beta/y.pdf")])
    retrieval = FakeRetrieval(OK, catalog=catalog)
    events, raw = _log_of(
        settings, auth_headers, FakeOllama(generating(["Ok [S1]."])), retrieval,
        f"[pratica={marker} Alfa] {marker}", stream,
    )  # fmt: skip
    if marker in raw:
        pytest.fail("a folder name, the syntax or the question is in the log")
    (event,) = events
    assert (event["practice"], event["practice_candidates"]) == ("explicit", 1)
    assert event["relevance_path"] == "none"
    events, raw = _log_of(
        settings, auth_headers, FakeOllama(), retrieval, f"pratica {marker}", stream
    )
    if marker in raw:
        pytest.fail("a folder name or the question is in the log")
    assert [(e["outcome"], e["practice"], e["practice_candidates"]) for e in events] == [
        ("practice_choice", "ambiguous", 2)
    ]

import json
import uuid
from collections.abc import Callable

import httpx
import pytest

from llw_core.cloud.anonymizer_client import Analysis, AnonymizerClient
from llw_core.cloud.store import MappingRow
from llw_core.errors import CoreError, ErrorCode

pytestmark = pytest.mark.anyio

MARKER = f"MARKER-PII-{uuid.uuid4()}"


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> AnonymizerClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5.0)
    return AnonymizerClient(http, "http://anonymizer:8000")


def _ok(
    text: str = "[PERSONA_1] ha scritto", mapping: list[dict[str, str]] | None = None
) -> dict[str, object]:
    return {
        "entities": [{"type": "PERSONA", "start": 0, "end": 5, "score": 0.9, "source": "model"}],
        "pseudonymized_text": text,
        "proposed_mapping": mapping
        if mapping is not None
        else [{"pseudonym": "[PERSONA_1]", "type": "PERSONA", "value": "Ottorino Bergamaschi"}],
    }


def _json(body: object, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, json=body)


async def test_request_payload_and_valid_response() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_ok())

    known = [MappingRow("[CF_1]", "CF", "RSSMRA80A01H501U")]
    result = await _client(handler).analyze("Ottorino Bergamaschi ha scritto", "conv-1", known)
    assert isinstance(result, Analysis)
    assert result.text == "[PERSONA_1] ha scritto"
    assert result.counts == {"PERSONA": 1}
    assert result.mapping == [MappingRow("[PERSONA_1]", "PERSONA", "Ottorino Bergamaschi")]
    body = json.loads(seen[0].content)
    assert body["conversation_id"] == "conv-1"
    assert body["known_entities"] == [
        {"type": "CF", "value": "RSSMRA80A01H501U", "pseudonym": "[CF_1]"}
    ]
    assert str(seen[0].url) == "http://anonymizer:8000/analyze"
    assert "Ottorino" not in repr(result)


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (413, {"error": "text_too_large"}, ErrorCode.ANON_TEXT_TOO_LARGE),
        (503, {"error": "model_unavailable"}, ErrorCode.ANON_BLOCKED),
        (503, {"error": "busy"}, ErrorCode.ANON_BLOCKED),
        (504, {"error": "timeout"}, ErrorCode.ANON_BLOCKED),
        (500, {"error": "analysis_failed"}, ErrorCode.ANON_BLOCKED),
        (404, {"error": "x"}, ErrorCode.ANON_BLOCKED),
        (422, {"detail": []}, ErrorCode.ANON_BLOCKED),
    ],
)
async def test_error_statuses_block(status: int, body: dict[str, object], code: ErrorCode) -> None:
    with pytest.raises(CoreError) as info:
        await _client(_json(body, status)).analyze("testo", "c", [])
    assert info.value.code is code


@pytest.mark.parametrize(
    "exc", [httpx.ConnectError("x"), httpx.ReadTimeout("x"), httpx.RemoteProtocolError("x")]
)
async def test_transport_errors_block(exc: Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    with pytest.raises(CoreError) as info:
        await _client(handler).analyze("testo", "c", [])
    assert info.value.code is ErrorCode.ANON_BLOCKED


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=[1, 2]),
        httpx.Response(200, json={"entities": []}),
        httpx.Response(200, json={"entities": [], "pseudonymized_text": 3, "proposed_mapping": []}),
        httpx.Response(
            200, json={"entities": [], "pseudonymized_text": "x", "proposed_mapping": [{"a": 1}]}
        ),
    ],
)
async def test_invalid_contract_blocks(response: httpx.Response) -> None:
    with pytest.raises(CoreError) as info:
        await _client(lambda r: response).analyze("testo", "c", [])
    assert info.value.code is ErrorCode.ANON_BLOCKED


async def test_error_body_is_never_propagated() -> None:
    body = {"error": MARKER}
    with pytest.raises(CoreError) as info:
        await _client(_json(body, 500)).analyze("testo", "c", [])
    assert MARKER not in str(info.value) and MARKER not in repr(info.value)


async def test_defensive_unknown_token_in_text_blocks() -> None:
    body = _ok(text="[PERSONA_1] e [SOCIETA_7] ")
    with pytest.raises(CoreError) as info:
        await _client(_json(body)).analyze("testo", "c", [])
    assert info.value.code is ErrorCode.ANON_BLOCKED


async def test_defensive_known_pseudonym_with_other_value_blocks() -> None:
    known = [MappingRow("[PERSONA_1]", "PERSONA", "Ottorino Bergamaschi")]
    body = _ok(
        mapping=[{"pseudonym": "[PERSONA_1]", "type": "PERSONA", "value": "Altro Nome"}],
    )
    with pytest.raises(CoreError):
        await _client(_json(body)).analyze("testo", "c", known)


async def test_defensive_value_left_in_text_blocks() -> None:
    body = _ok(text="[PERSONA_1] scrive a ottorino bergamaschi")
    with pytest.raises(CoreError) as info:
        await _client(_json(body)).analyze("testo", "c", [])
    assert info.value.code is ErrorCode.ANON_BLOCKED


async def test_short_values_are_not_checked_inside_words() -> None:
    body = _ok(
        text="[PERSONA_1] vive in Romano",
        mapping=[{"pseudonym": "[PERSONA_1]", "type": "PERSONA", "value": "Roma"}],
    )
    result = await _client(_json(body)).analyze("testo", "c", [])
    assert result.text.startswith("[PERSONA_1]")


@pytest.mark.parametrize(
    "mapping",
    [
        [{"pseudonym": "Ciao", "type": "PERSONA", "value": "Ottorino Bergamaschi"}],
        [{"pseudonym": "[PERSONA_1]", "type": "CF", "value": "Ottorino Bergamaschi"}],
        [{"pseudonym": "[PERSONA_1]", "type": "PERSONA", "value": "Ottorino Bergamaschi"}] * 2,
    ],
)
async def test_invalid_proposed_mapping_blocks(mapping: list[dict[str, str]]) -> None:
    with pytest.raises(CoreError) as info:
        await _client(_json(_ok(mapping=mapping))).analyze("testo", "c", [])
    assert info.value.code is ErrorCode.ANON_BLOCKED

import httpx
import pytest
from fakes import FakeLiteLLM

from llw_core.cloud.litellm_client import CloudSendError, LiteLLMClient
from llw_core.errors import ErrorCode

pytestmark = pytest.mark.anyio

KEY = "k" * 40
BODY = '{"messages":[{"content":"già [PERSONA_1]","role":"user"}],"model":"studio-cloud"}'.encode()


def _client(fake: FakeLiteLLM) -> LiteLLMClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake), timeout=5.0)
    return LiteLLMClient(http, "http://litellm:4000", KEY)


async def test_posts_the_exact_bytes_with_the_master_key_and_reads_the_answer() -> None:
    fake = FakeLiteLLM("ciao")
    result = await _client(fake).send(BODY)
    request = fake.requests[0]
    assert str(request.url) == "http://litellm:4000/v1/chat/completions"
    assert request.content == BODY
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["content-type"] == "application/json"
    assert (result.content, result.prompt_tokens, result.completion_tokens) == ("ciao", 11, 5)
    assert result.cost_usd == pytest.approx(0.0042)
    assert "ciao" not in repr(result) and KEY not in repr(_client(fake))
    assert len(fake.requests) == 1  # no retry


@pytest.mark.parametrize(
    ("fake", "code", "outcome"),
    [
        (FakeLiteLLM(raises=httpx.ConnectError("x")), ErrorCode.CLOUD_UNAVAILABLE, "not_sent"),
        (FakeLiteLLM(raises=httpx.ConnectTimeout("x")), ErrorCode.CLOUD_UNAVAILABLE, "not_sent"),
        (FakeLiteLLM(raises=httpx.ReadTimeout("x")), ErrorCode.CLOUD_TIMEOUT, "uncertain"),
        (FakeLiteLLM(raises=httpx.RemoteProtocolError("x")), ErrorCode.CLOUD_ERROR, "uncertain"),
        (FakeLiteLLM(status=400), ErrorCode.CLOUD_ERROR, "provider_error"),
        (FakeLiteLLM(status=429), ErrorCode.CLOUD_ERROR, "provider_error"),
        (FakeLiteLLM(status=500), ErrorCode.CLOUD_ERROR, "provider_error"),
    ],
)
async def test_failures_are_classified_without_retry(
    fake: FakeLiteLLM, code: ErrorCode, outcome: str
) -> None:
    with pytest.raises(CloudSendError) as info:
        await _client(fake).send(BODY)
    assert info.value.code is code and info.value.outcome == outcome
    assert len(fake.requests) == 1


async def test_malformed_success_is_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(CloudSendError) as info:
        await LiteLLMClient(http, "http://litellm:4000", KEY).send(BODY)
    assert info.value.outcome == "provider_error"

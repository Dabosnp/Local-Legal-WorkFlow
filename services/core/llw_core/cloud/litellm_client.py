"""Client of the litellm gateway (INV-1): used ONLY by `llw_core.cloud.approve`.

It posts the exact bytes of the approved draft (never re-serialized), with no retry. Error
bodies are never read into logs or exceptions. The master key lives in a private attribute.
"""

import json
from dataclasses import dataclass, field

import httpx

from llw_core.errors import ErrorCode


class CloudSendError(Exception):
    """The call failed. `outcome` goes to the audit log: not_sent, uncertain, provider_error."""

    def __init__(self, code: ErrorCode, outcome: str) -> None:
        super().__init__(code.value)
        self.code = code
        self.outcome = outcome


@dataclass(frozen=True)
class CloudResult:
    content: str = field(repr=False)
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


class LiteLLMClient:
    def __init__(self, client: httpx.AsyncClient, base_url: str, master_key: str) -> None:
        self._client = client
        self._url = base_url.rstrip("/") + "/v1/chat/completions"
        self._auth = f"Bearer {master_key}"

    def __repr__(self) -> str:
        return "LiteLLMClient(<redacted>)"

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send(self, body: bytes) -> CloudResult:
        try:
            response = await self._client.post(
                self._url,
                content=body,
                headers={"Authorization": self._auth, "Content-Type": "application/json"},
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise CloudSendError(ErrorCode.CLOUD_UNAVAILABLE, "not_sent") from None
        except httpx.ReadTimeout:
            raise CloudSendError(ErrorCode.CLOUD_TIMEOUT, "uncertain") from None
        except httpx.HTTPError:
            raise CloudSendError(ErrorCode.CLOUD_ERROR, "uncertain") from None
        if response.status_code != 200:
            raise CloudSendError(ErrorCode.CLOUD_ERROR, "provider_error")
        try:
            data = json.loads(response.content)
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError
            usage = data.get("usage") or {}
            prompt = _int(usage.get("prompt_tokens"))
            completion = _int(usage.get("completion_tokens"))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise CloudSendError(ErrorCode.CLOUD_ERROR, "provider_error") from None
        try:
            cost = max(0.0, float(response.headers.get("x-litellm-response-cost", "0")))
        except ValueError:
            cost = 0.0
        return CloudResult(content, prompt, completion, cost)

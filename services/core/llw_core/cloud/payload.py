"""Canonical payload sent to litellm and its hash (plan 007, D17).

`build` serializes the body once; the hash is computed on those exact bytes and the same
bytes are the HTTP body of the call (see litellm_client). Nothing here logs.
"""

import hashlib
import json
from typing import Any


def canonical_bytes(body: dict[str, Any]) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def build(
    model: str, messages: list[dict[str, str]], max_tokens: int, temperature: float = 0.2
) -> bytes:
    return canonical_bytes(
        {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def messages_of(payload: bytes) -> list[dict[str, str]]:
    body = json.loads(payload)
    return [{"role": str(m["role"]), "content": str(m["content"])} for m in body["messages"]]


def with_messages(payload: bytes, messages: list[dict[str, str]]) -> bytes:
    body = json.loads(payload)
    body["messages"] = messages
    return canonical_bytes(body)

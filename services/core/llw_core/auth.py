"""Internal-key authentication and user identity from Open WebUI headers (ADR 009).

Order enforced by the dependencies: key (401) -> identity (400) -> admin role (403).
Nothing from the headers (token, name, email) is ever logged.
"""

import hashlib
import hmac
import logging
from typing import Annotated
from urllib.parse import unquote

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from llw_core.errors import CoreError, ErrorCode

_log = logging.getLogger("llw_core.auth")

MAX_ID_LEN = 128


def key_digest(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


async def require_internal_key(request: Request) -> None:
    header = request.headers.get("authorization")
    outcome = "missing"
    if header is not None:
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() == "bearer" and token:
            candidate = hashlib.sha256(token.encode("utf-8")).digest()
            if hmac.compare_digest(candidate, request.app.state.internal_key_digest):
                return
            outcome = "invalid"
        else:
            outcome = "malformed"
    _log.warning("auth_rejected", extra={"outcome": outcome})
    raise CoreError(ErrorCode.AUTH_INVALID)


class UserContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    role: str | None = None
    name: str | None = Field(default=None, repr=False)
    email: str | None = Field(default=None, repr=False)
    chat_id: str | None = None


def _valid_id(value: str | None) -> bool:
    return (
        value is not None
        and 1 <= len(value) <= MAX_ID_LEN
        and all(ch.isprintable() for ch in value)
    )


def get_user_context(request: Request) -> UserContext | None:
    """Identity forwarded by Open WebUI, or None when absent or invalid."""
    headers = request.headers
    user_id = headers.get("x-openwebui-user-id")
    if not _valid_id(user_id) or user_id is None:
        return None
    chat_id = headers.get("x-openwebui-chat-id")
    name = headers.get("x-openwebui-user-name")
    ctx = UserContext(
        user_id=user_id,
        role=headers.get("x-openwebui-user-role"),
        name=unquote(name) if name is not None else None,
        email=headers.get("x-openwebui-user-email"),
        chat_id=chat_id if _valid_id(chat_id) else None,
    )
    request.state.user_id = ctx.user_id
    return ctx


def require_user(
    ctx: Annotated[UserContext | None, Depends(get_user_context)],
) -> UserContext:
    if ctx is None:
        raise CoreError(ErrorCode.USER_IDENTITY_MISSING)
    return ctx


def require_admin(user: Annotated[UserContext, Depends(require_user)]) -> UserContext:
    if user.role != "admin":
        raise CoreError(ErrorCode.FORBIDDEN_ADMIN)
    return user

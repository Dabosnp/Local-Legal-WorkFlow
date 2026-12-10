"""OpenAI-compatible router consumed by Open WebUI. Every route needs the internal key."""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from llw_core.auth import UserContext, get_user_context, require_internal_key, require_user
from llw_core.chat import archive, cloud, local
from llw_core.chat.schemas import ChatCompletionRequest
from llw_core.errors import CoreError, ErrorCode
from llw_core.models_catalog import CREATED, VirtualModel, resolve

router = APIRouter(prefix="/v1", dependencies=[Depends(require_internal_key)])


@router.get("/models")
async def list_models(
    _: Annotated[UserContext | None, Depends(get_user_context)],
) -> dict[str, Any]:
    # Key only: Open WebUI may list models without a known user (R2). The optional identity
    # dependency just records user_id in the request log when the headers are present.
    return {
        "object": "list",
        "data": [
            {"id": m.value, "object": "model", "created": CREATED, "owned_by": "llw"}
            for m in VirtualModel
        ],
    }


_log = logging.getLogger("llw_core.chat")


@router.post("/chat/completions")
async def chat_completions(
    body: ChatCompletionRequest,
    user: Annotated[UserContext, Depends(require_user)],
    request: Request,
) -> Response:
    model = resolve(body.model)
    if model is None:
        # The requested name is never echoed nor logged.
        _log.info(
            "chat_completion",
            extra={"user_id": user.user_id, "outcome": "unknown_model", "stream": body.stream},
        )
        raise CoreError(ErrorCode.MODEL_NOT_FOUND)
    if model is VirtualModel.STUDIO_CLOUD_ANONIMIZZATO:
        return await cloud.complete(body, user, request.app.state.drafts)
    if model is VirtualModel.ARCHIVIO_CLOUD_ANONIMIZZATO:
        return await cloud.complete(
            body, user, request.app.state.drafts, request.app.state.archive_context
        )
    if model is VirtualModel.ARCHIVIO_LOCALE:
        return await archive.complete(
            body, user, request.app.state.ollama, request.app.state.settings,
            request.app.state.retrieval,
        )  # fmt: skip
    return await local.complete(body, user, request.app.state.ollama, request.app.state.settings)

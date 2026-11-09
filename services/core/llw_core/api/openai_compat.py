"""OpenAI-compatible router consumed by Open WebUI. Every route needs the internal key."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from llw_core.auth import UserContext, get_user_context, require_internal_key
from llw_core.models_catalog import CREATED, VirtualModel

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

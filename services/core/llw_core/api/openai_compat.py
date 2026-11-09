"""OpenAI-compatible router consumed by Open WebUI. Every route needs the internal key."""

from fastapi import APIRouter, Depends

from llw_core.auth import require_internal_key

router = APIRouter(prefix="/v1", dependencies=[Depends(require_internal_key)])

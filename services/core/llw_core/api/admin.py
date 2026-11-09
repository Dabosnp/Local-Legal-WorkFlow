"""Factory of the admin router (INV-8): internal key AND Open WebUI admin role.

No production route yet; the real endpoints (/rag/status, /rag/reindex, /audit/export)
arrive with their plans and must be added to a router built here.
"""

from fastapi import APIRouter, Depends

from llw_core.auth import require_admin, require_internal_key


def make_admin_router(prefix: str = "") -> APIRouter:
    return APIRouter(
        prefix=prefix, dependencies=[Depends(require_internal_key), Depends(require_admin)]
    )

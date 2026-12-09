"""Admin routes (INV-8): internal key AND Open WebUI admin role.

`/audit/export` (plan 007) lives here; `/rag/status` and `/rag/reindex` (plan 008) are in
`llw_core.api.rag`, built from `make_admin_router`.
"""

import logging
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from llw_core.audit.chain import AuditLog, AuditRow, VerifyResult
from llw_core.audit.export import build_csv
from llw_core.auth import UserContext, require_admin, require_internal_key
from llw_core.cloud.store import Store

_log = logging.getLogger("llw_core.audit")


def make_admin_router(prefix: str = "") -> APIRouter:
    return APIRouter(
        prefix=prefix, dependencies=[Depends(require_internal_key), Depends(require_admin)]
    )


router = make_admin_router("/audit")


@router.get("/export")
async def audit_export(
    request: Request,
    user: Annotated[UserContext, Depends(require_admin)],
    format: Annotated[str, Query(pattern="^csv$")],  # noqa: A002
) -> Response:
    store: Store = request.app.state.store
    audit: AuditLog = request.app.state.audit

    def work(conn: sqlite3.Connection) -> tuple[list[AuditRow], VerifyResult]:
        return audit.rows(conn), audit.verify(conn)

    rows, verification = await store.db.run(work)
    _log.info(
        "audit_export",
        extra={
            "user_id": user.user_id,
            "count": len(rows),
            "outcome": "ok" if verification.ok else "integrity_broken",
        },
    )
    return Response(
        content=build_csv(rows, verification),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="registro-invii.csv"'},
    )

"""RAG administration routes (plan 008, step 14; ADR 009, INV-8): internal key AND admin role.

Responses carry counts, states and (for admins, D6) relative paths of failed or low-text
documents; never extracted text. Logs carry counts and outcomes only: no paths (INV-5).
"""

import logging
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal

from fastapi import Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from llw_core.api.admin import make_admin_router
from llw_core.auth import UserContext, require_admin
from llw_core.errors import CoreError, ErrorCode
from llw_core.rag.paths import normalize_rel
from llw_core.rag.settings import RagSettings
from llw_core.rag.state import StateDB

_log = logging.getLogger("llw_core.rag")
router = make_admin_router("/rag")
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f\\]")
_MODEL_PROBLEMS = ("embed_model_missing", "embed_model_mismatch")


class ReindexBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["all", "folder"]
    path: str | None = None

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        # No message carries the value: the handler answers with the generic catalogue body.
        if not value or _BAD_CHARS.search(value) or len(value) > 1024:
            raise ValueError("invalid")
        rel = normalize_rel(value).strip("/")
        parts = rel.split("/")
        if value.startswith("/") or ":" in parts[0] or any(p in ("", ".", "..") for p in parts):
            raise ValueError("invalid")
        return rel

    @model_validator(mode="after")
    def _scope_matches_path(self) -> "ReindexBody":
        if (self.scope == "folder") != (self.path is not None):
            raise ValueError("invalid")
        return self


class ConfirmDeletionsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # strict: "6", 6.5 and true are not the number the admin read in /rag/status
    expected_count: Annotated[int, Field(strict=True, ge=1)]


def _rag_settings(request: Request) -> RagSettings:
    settings = getattr(request.app.state, "rag_settings", None)
    if settings is None:
        try:
            settings = RagSettings()
        except ValueError:
            raise CoreError(ErrorCode.RAG_UNAVAILABLE) from None
        request.app.state.rag_settings = settings
    return settings


@contextmanager
def _state(request: Request) -> Iterator[StateDB]:
    settings = _rag_settings(request)
    try:
        db = StateDB(settings.index_dir / "state.db", index_dir=settings.index_dir)
    except (OSError, sqlite3.Error, RuntimeError):
        raise CoreError(ErrorCode.RAG_UNAVAILABLE) from None
    try:
        yield db
    except sqlite3.Error:
        raise CoreError(ErrorCode.RAG_UNAVAILABLE) from None
    finally:
        db.close()


@router.get("/status")
def rag_status(
    request: Request,
    user: Annotated[UserContext, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    settings = _rag_settings(request)
    with _state(request) as db:
        worker = db.get_worker_status()
        last_confirmation = db.latest_deletion_confirmation()
        counts = db.counts()
        failed = db.list_by_state("failed", limit, offset)
        low_text = db.list_low_text(limit, offset)
    body = {
        "worker": {
            "state": worker.state,
            "heartbeat_at": worker.heartbeat_at,
            "last_scan_at": worker.last_scan_at,
            "archive_available": worker.archive_available,
            "message_code": worker.message_code,
            # documents missing while the mass-deletion guard is paused (T-36), else null
            "pending_deletions": (
                worker.paused_deletions if worker.message_code == "mass_deletion_paused" else None
            ),
            "deletion_confirmation": (
                None
                if last_confirmation is None
                else {"id": last_confirmation.id, "outcome": last_confirmation.outcome}
            ),
        },
        "counts": {
            k: counts.get(k, 0)
            for k in ("indexed", "queued", "processing", "failed", "skipped", "deleted", "low_text")
        },
        "embed_model": {
            "name": settings.embed_model,
            "digest_ok": bool(settings.embed_model_digest)
            and worker.message_code not in _MODEL_PROBLEMS,
        },
        "failed": [
            {
                "doc_id": d.doc_id,
                "rel_path": d.rel_path,
                "error_code": d.error_code,
                "attempts": d.attempts,
                "updated_at": d.updated_at,
            }
            for d in failed
        ],
        "low_text": [{"doc_id": d.doc_id, "rel_path": d.rel_path} for d in low_text],
    }
    _log.info(
        "rag_status",
        extra={"user_id": user.user_id, "count": counts.get("indexed", 0), "outcome": "ok"},
    )
    return body


@router.post("/reindex", status_code=202)
def rag_reindex(
    body: ReindexBody,
    request: Request,
    user: Annotated[UserContext, Depends(require_admin)],
) -> JSONResponse:
    with _state(request) as db:
        if db.has_pending_reindex(body.scope, body.path):
            _log.info(
                "rag_reindex_requested", extra={"user_id": user.user_id, "outcome": "pending"}
            )
            raise CoreError(ErrorCode.RAG_REINDEX_PENDING)
        request_id = db.add_reindex_request(body.scope, body.path, user.user_id)
    _log.info(
        "rag_reindex_requested",
        extra={"user_id": user.user_id, "count": request_id, "outcome": "accepted"},
    )
    return JSONResponse(status_code=202, content={"request_id": request_id})


@router.post("/confirm-deletions", status_code=202)
def rag_confirm_deletions(
    body: ConfirmDeletionsBody,
    request: Request,
    user: Annotated[UserContext, Depends(require_admin)],
) -> JSONResponse:
    """Confirm a paused mass deletion (T-36). Valid only while the guard is paused and only
    for the number of missing documents the admin saw; the worker re-checks it and uses it once.
    An unavailable archive (disk detached) is never confirmable."""
    extra = {"user_id": user.user_id, "count": body.expected_count}
    with _state(request) as db:
        worker = db.get_worker_status()
        paused = worker.paused_deletions if worker.message_code == "mass_deletion_paused" else None
        if db.has_pending_deletion_confirmation():
            _log.info("rag_deletions_confirm_requested", extra={**extra, "outcome": "pending"})
            raise CoreError(ErrorCode.RAG_CONFIRM_PENDING)
        if paused is None:
            _log.info("rag_deletions_confirm_requested", extra={**extra, "outcome": "not_paused"})
            raise CoreError(ErrorCode.RAG_NOTHING_TO_CONFIRM)
        if paused != body.expected_count:
            _log.info("rag_deletions_confirm_requested", extra={**extra, "outcome": "changed"})
            raise CoreError(ErrorCode.RAG_DELETIONS_CHANGED)
        request_id = db.add_deletion_confirmation(body.expected_count, user.user_id)
    _log.info("rag_deletions_confirm_requested", extra={**extra, "outcome": "accepted"})
    return JSONResponse(status_code=202, content={"request_id": request_id})

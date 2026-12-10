"""Draft routes: read (GET), correct the masking (PATCH). Approval is added in step 11.

Every route needs the internal key and an identified user; the author-only rule (D2) is
enforced in `DraftService.load`. Bodies and errors never echo values.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from llw_core.auth import UserContext, require_internal_key, require_user
from llw_core.cloud.approve import Approver
from llw_core.cloud.drafts import DraftService, DraftView
from llw_core.cloud.masking import AddItem

router = APIRouter(prefix="/drafts", dependencies=[Depends(require_internal_key)])

MAX_ITEMS = 50


class AddBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(repr=False, min_length=1, max_length=300)
    type: str = Field(max_length=20)


class PatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_sha256: str = Field(min_length=64, max_length=64)
    add: list[AddBody] = Field(default_factory=list, max_length=MAX_ITEMS, repr=False)
    remove: list[str] = Field(default_factory=list, max_length=MAX_ITEMS, repr=False)


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_sha256: str = Field(min_length=64, max_length=64)


def _drafts(request: Request) -> DraftService:
    service: DraftService = request.app.state.drafts
    return service


def _view_body(view: DraftView) -> dict[str, Any]:
    return {
        "draft_id": view.draft_id,
        "state": view.state,
        "expires_at": view.expires_at,
        "payload_sha256": view.payload_sha256,
        "preview_markdown": view.preview_markdown,
        "pseudonymized_messages": view.pseudonymized_messages,
        "entity_counts": view.entity_counts,
    }


@router.get("/current")
async def get_current(
    user: Annotated[UserContext, Depends(require_user)], request: Request
) -> dict[str, Any]:
    service = _drafts(request)
    return _view_body(await service.view(await service.current(user)))


@router.get("/{draft_id}")
async def get_draft(
    draft_id: str, user: Annotated[UserContext, Depends(require_user)], request: Request
) -> dict[str, Any]:
    service = _drafts(request)
    draft = await service.load(draft_id, user, same_chat=False, strict=False)
    return _view_body(await service.view(draft))


@router.patch("/{draft_id}")
async def patch_draft(
    draft_id: str,
    body: PatchBody,
    user: Annotated[UserContext, Depends(require_user)],
    request: Request,
) -> dict[str, Any]:
    view = await _drafts(request).patch(
        user,
        draft_id,
        body.expected_sha256,
        [AddItem(a.text, a.type) for a in body.add],
        body.remove,
    )
    return _view_body(view)


@router.post("/{draft_id}/approve")
async def approve_draft(
    draft_id: str,
    body: ApproveBody,
    user: Annotated[UserContext, Depends(require_user)],
    request: Request,
) -> dict[str, Any]:
    approver: Approver = request.app.state.approver
    result = await approver.approve(user, draft_id, body.draft_sha256)
    return {
        "content": result.content,
        "warnings": result.warnings,
        "audit_seq": result.audit_seq,
        "display_markdown": result.display_markdown,
    }

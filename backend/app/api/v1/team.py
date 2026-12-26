from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.permissions import (
    WorkspaceRoleContext,
    get_workspace_role_context,
    require_team_manager,
)
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.user import User
from app.services.team_service import (
    _UNSET,
    TeamServiceError,
    accept_invitation,
    create_invitation,
    get_team_overview,
    list_invitations,
    list_team_members,
    remove_team_member,
    revoke_invitation,
    update_team_member,
)
from app.services.usage_service import SubscriptionLimitExceededError

router = APIRouter(prefix="/team", tags=["team"])


class MemberUpdateRequest(BaseModel):
    """Update a workspace member's role, permissions, or unverified FB reference URL."""

    model_config = ConfigDict(extra="forbid")

    role: Optional[str] = Field(default=None, max_length=24)
    permissions: Optional[dict[str, bool]] = None
    facebook_profile_url: Optional[str] = Field(default=None, max_length=500)


class InviteCreateRequest(BaseModel):
    """Create a pending workspace invitation.

    `extra='forbid'` blocks untrusted fields (workspace_id, token_hash, status,
    is_owner, facebook_profile_verified, etc.).
    """

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    role: str = Field(default="MODERATOR", max_length=24)
    permissions: Optional[dict[str, bool]] = None
    facebook_profile_url: Optional[str] = Field(default=None, max_length=500)


class InviteAcceptRequest(BaseModel):
    """Accept a pending workspace invitation with the one-time raw token."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=16, max_length=256)


def _handle_team_error(exc: TeamServiceError) -> HTTPException:
    return HTTPException(status_code=exc.http_status, detail=exc.message)


@router.get("/overview")
def get_overview(
    ctx: WorkspaceRoleContext = Depends(get_workspace_role_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return caller role, permissions, team capacity, and active/pending counts."""
    return get_team_overview(db, ctx)


@router.get("/members")
def get_members(
    ctx: WorkspaceRoleContext = Depends(get_workspace_role_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace members (includes implicit workspace OWNER for legacy creators)."""
    return {"items": list_team_members(db, ctx)}


@router.patch("/members/{member_id}")
def patch_member(
    member_id: uuid.UUID,
    payload: MemberUpdateRequest,
    ctx: WorkspaceRoleContext = Depends(require_team_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a member's role/permissions (OWNER/ADMIN only; cannot demote last OWNER)."""
    fb_arg = (
        payload.facebook_profile_url
        if "facebook_profile_url" in payload.model_fields_set
        else _UNSET
    )
    try:
        member = update_team_member(
            db,
            ctx,
            member_id,
            role=payload.role,
            permissions=payload.permissions,
            facebook_profile_url=fb_arg,
        )
    except TeamServiceError as exc:
        raise _handle_team_error(exc) from exc
    return {"member": member}


@router.delete("/members/{member_id}")
def delete_member(
    member_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_team_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Remove a member (OWNER/ADMIN only; cannot remove last OWNER or self-owner)."""
    try:
        return remove_team_member(db, ctx, member_id)
    except TeamServiceError as exc:
        raise _handle_team_error(exc) from exc


@router.get("/invitations")
def get_invitations(
    ctx: WorkspaceRoleContext = Depends(require_team_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List pending and recent invitations (never exposes token_hash)."""
    return {"items": list_invitations(db, ctx)}


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
def post_invitation(
    payload: InviteCreateRequest,
    ctx: WorkspaceRoleContext = Depends(require_team_manager),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a pending invitation; raw token is returned ONCE in `invite_token_once`."""
    try:
        return create_invitation(
            db,
            ctx,
            current_user,
            email=payload.email,
            role=payload.role,
            permissions=payload.permissions,
            facebook_profile_url=payload.facebook_profile_url,
        )
    except SubscriptionLimitExceededError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc
    except TeamServiceError as exc:
        raise _handle_team_error(exc) from exc


@router.delete("/invitations/{invitation_id}")
def delete_invitation(
    invitation_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_team_manager),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Revoke a pending workspace invitation."""
    try:
        return {"invitation": revoke_invitation(db, ctx, invitation_id)}
    except TeamServiceError as exc:
        raise _handle_team_error(exc) from exc


@router.post("/invitations/accept")
def post_accept_invitation(
    payload: InviteAcceptRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Explicitly accept a pending workspace invitation as an authenticated user."""
    try:
        return accept_invitation(db, current_user, payload.token)
    except SubscriptionLimitExceededError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc
    except TeamServiceError as exc:
        raise _handle_team_error(exc) from exc

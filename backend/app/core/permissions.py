from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional
import uuid

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.team import (
    PERMISSION_KEYS,
    ROLE_DEFAULT_PERMISSIONS,
    TEAM_ROLES,
    WorkspaceMembership,
)
from app.models.user import User

ROLE_OWNER = "OWNER"
ROLE_ADMIN = "ADMIN"
ROLE_MODERATOR = "MODERATOR"
ROLE_VIEWER = "VIEWER"

ALL_ROLES: tuple[str, ...] = TEAM_ROLES
INVITABLE_ROLES: tuple[str, ...] = (ROLE_ADMIN, ROLE_MODERATOR, ROLE_VIEWER)

ROLE_RANK: dict[str, int] = {
    ROLE_VIEWER: 1,
    ROLE_MODERATOR: 2,
    ROLE_ADMIN: 3,
    ROLE_OWNER: 4,
}

# Hard role ceilings ensure permission overrides can never escalate privileges.
_MODERATOR_FORBIDDEN_KEYS: frozenset[str] = frozenset(
    {
        "can_manage_billing",
        "can_manage_team",
        "can_manage_pages",
        "can_manage_ai",
    }
)
_VIEWER_ALLOWED_KEYS: frozenset[str] = frozenset({"can_view_analytics"})


@dataclass(frozen=True)
class WorkspaceRoleContext:
    """Resolved workspace-scoped RBAC context for an authenticated user."""

    workspace_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    permissions: dict[str, bool]
    is_owner: bool
    is_implicit_owner: bool
    membership: Optional[WorkspaceMembership] = None


def normalize_role(role: str) -> str:
    """Normalize and validate a workspace role string."""
    normalized = str(role or "").strip().upper()
    if normalized not in ROLE_DEFAULT_PERMISSIONS:
        raise ValueError(
            f"Invalid role '{role}'. Allowed roles: {', '.join(TEAM_ROLES)}."
        )
    return normalized


def default_permissions_for_role(role: str) -> dict[str, bool]:
    """Return a fresh copy of default permissions for the given role."""
    normalized = normalize_role(role)
    return dict(ROLE_DEFAULT_PERMISSIONS[normalized])


def sanitize_permissions_for_role(
    role: str,
    overrides: Optional[Mapping[str, Any]] = None,
) -> dict[str, bool]:
    """Compute effective permissions dict clamped by strict role boundaries."""
    normalized = normalize_role(role)
    perms = dict(ROLE_DEFAULT_PERMISSIONS[normalized])

    if normalized == ROLE_OWNER:
        # OWNER always retains full access.
        return {k: True for k in PERMISSION_KEYS}

    if overrides:
        for key in PERMISSION_KEYS:
            if key in overrides and isinstance(overrides[key], bool):
                perms[key] = overrides[key]

    if normalized == ROLE_MODERATOR:
        for forbidden in _MODERATOR_FORBIDDEN_KEYS:
            perms[forbidden] = False
    elif normalized == ROLE_VIEWER:
        for key in PERMISSION_KEYS:
            if key not in _VIEWER_ALLOWED_KEYS:
                perms[key] = False

    return {key: bool(perms.get(key, False)) for key in PERMISSION_KEYS}


def has_permission(
    subject: WorkspaceRoleContext | Mapping[str, Any],
    permission_key: str,
) -> bool:
    """Return True if the context or permission dict grants `permission_key`."""
    if isinstance(subject, WorkspaceRoleContext):
        if subject.role == ROLE_OWNER or subject.is_owner:
            return True
        return bool(subject.permissions.get(permission_key, False))
    return bool(subject.get(permission_key, False))


def resolve_workspace_membership(
    db: Session,
    user: User,
    workspace_id: Optional[uuid.UUID] = None,
) -> WorkspaceRoleContext:
    """Resolve `user`'s role and permissions inside `workspace_id`.

    Backwards compatibility:
    Existing workspace creator users who do not yet have a `WorkspaceMembership`
    row are transparently treated as implicit `OWNER` of their own workspace.
    """
    target_ws_id = workspace_id or user.workspace_id

    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == target_ws_id,
            WorkspaceMembership.user_id == user.id,
        )
    )

    if membership is not None:
        if membership.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your membership in this workspace is inactive or has been removed.",
            )
        role = normalize_role(membership.role)
        perms = sanitize_permissions_for_role(role, membership.permissions)
        return WorkspaceRoleContext(
            workspace_id=target_ws_id,
            user_id=user.id,
            role=role,
            permissions=perms,
            is_owner=bool(membership.is_owner or role == ROLE_OWNER),
            is_implicit_owner=False,
            membership=membership,
        )

    # Transparent OWNER fallback for existing workspace creators without a membership row.
    if target_ws_id == user.workspace_id:
        return WorkspaceRoleContext(
            workspace_id=target_ws_id,
            user_id=user.id,
            role=ROLE_OWNER,
            permissions=default_permissions_for_role(ROLE_OWNER),
            is_owner=True,
            is_implicit_owner=True,
            membership=None,
        )

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to this workspace.",
    )


def get_workspace_role_context(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceRoleContext:
    """FastAPI dependency returning the authenticated user's workspace RBAC context."""
    return resolve_workspace_membership(db, current_user)


def require_workspace_role(*allowed_roles: str) -> Callable[..., WorkspaceRoleContext]:
    """FastAPI dependency factory requiring one of the specified workspace roles."""
    normalized_allowed = frozenset(normalize_role(r) for r in allowed_roles)

    def _dependency(
        ctx: WorkspaceRoleContext = Depends(get_workspace_role_context),
    ) -> WorkspaceRoleContext:
        if ctx.role not in normalized_allowed:
            allowed_label = ", ".join(sorted(normalized_allowed))
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient workspace role ({ctx.role}). "
                    f"Required: {allowed_label}."
                ),
            )
        return ctx

    return _dependency


def require_permission(permission_key: str) -> Callable[..., WorkspaceRoleContext]:
    """FastAPI dependency factory requiring a specific workspace permission flag."""
    if permission_key not in PERMISSION_KEYS:
        raise ValueError(f"Unknown permission key: {permission_key}")

    def _dependency(
        ctx: WorkspaceRoleContext = Depends(get_workspace_role_context),
    ) -> WorkspaceRoleContext:
        if not has_permission(ctx, permission_key):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied: '{permission_key}' is required.",
            )
        return ctx

    return _dependency


def require_team_manager(
    ctx: WorkspaceRoleContext = Depends(get_workspace_role_context),
) -> WorkspaceRoleContext:
    """Require OWNER or ADMIN with `can_manage_team` permission."""
    if ctx.role not in (ROLE_OWNER, ROLE_ADMIN) or not has_permission(ctx, "can_manage_team"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only workspace OWNER or ADMIN with team management access can perform this action.",
        )
    return ctx


require_owner = require_workspace_role(ROLE_OWNER)

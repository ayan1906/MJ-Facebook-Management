from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any, Optional
from urllib.parse import urlparse
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.permissions import (
    INVITABLE_ROLES,
    ROLE_ADMIN,
    ROLE_OWNER,
    WorkspaceRoleContext,
    default_permissions_for_role,
    has_permission,
    normalize_role,
    sanitize_permissions_for_role,
)
from app.models.billing import SubscriptionEvent
from app.models.facebook_page import FacebookPage
from app.models.team import (
    WorkspaceInvitation,
    WorkspaceMembership,
)
from app.models.user import User
from app.services.subscription_service import ensure_utc
from app.services.usage_service import (
    SubscriptionLimitExceededError,
    check_usage_limit,
    enforce_usage_limit,
)

DEFAULT_INVITE_EXPIRY_DAYS = 7
FACEBOOK_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "facebook.com",
        "www.facebook.com",
        "m.facebook.com",
        "web.facebook.com",
        "fb.com",
        "www.fb.com",
    }
)
UNVERIFIED_FB_NOTE = (
    "Unverified reference URL only — NEVER grants identity verification or Meta Page access."
)

_UNSET: Any = object()


class TeamServiceError(Exception):
    """Base error for team & invitation domain failures."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "team_error",
        http_status: int = 400,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


class TeamPermissionError(TeamServiceError):
    def __init__(self, message: str = "Permission denied.") -> None:
        super().__init__(message, code="team_permission_denied", http_status=403)


class TeamNotFoundError(TeamServiceError):
    def __init__(self, message: str = "Requested team resource was not found.") -> None:
        super().__init__(message, code="team_not_found", http_status=404)


class TeamConflictError(TeamServiceError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="team_conflict", http_status=409)


class TeamValidationError(TeamServiceError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="team_validation_error", http_status=400)


class TeamInviteGoneError(TeamServiceError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="invitation_unavailable", http_status=410)


def hash_invite_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a raw invitation token."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def generate_invite_token() -> tuple[str, str]:
    """Generate a cryptographically random URL-safe token and its SHA-256 hash.

    Returns `(raw_token, token_hash)`. ONLY `token_hash` is persisted in DB.
    """
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_invite_token(raw_token)


def validate_facebook_profile_url(raw_url: Optional[str]) -> Optional[str]:
    """Validate an optional Facebook profile URL as an unverified reference string."""
    if raw_url is None:
        return None
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    if len(cleaned) > 500:
        raise TeamValidationError("Facebook profile URL must be 500 characters or fewer.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise TeamValidationError("Facebook profile URL must start with http:// or https://.")
    if parsed.username or parsed.password:
        raise TeamValidationError("Facebook profile URL must not contain credentials.")

    host = (parsed.hostname or "").lower()
    if host not in FACEBOOK_ALLOWED_HOSTS:
        raise TeamValidationError(
            "Facebook profile URL must point to facebook.com or fb.com."
        )
    if not parsed.path or parsed.path == "/":
        raise TeamValidationError("Please provide a specific Facebook profile URL path.")

    return cleaned


def _record_team_audit_event(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    event_type: str,
    actor_id: Optional[uuid.UUID],
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> None:
    """Record a workspace-scoped immutable team audit entry in SubscriptionEvent.

    SECURITY: Caller must NEVER include raw invitation tokens or token hashes
    in `metadata`.
    """
    safe_meta = dict(metadata or {})
    safe_meta.pop("token", None)
    safe_meta.pop("raw_token", None)
    safe_meta.pop("token_hash", None)
    safe_meta.pop("invite_token_once", None)

    db.add(
        SubscriptionEvent(
            workspace_id=workspace_id,
            subscription_id=None,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            actor_id=actor_id,
            event_metadata=safe_meta,
        )
    )


def _normalize_email(email: str) -> str:
    cleaned = str(email or "").strip().lower()
    if not cleaned or "@" not in cleaned or "." not in cleaned.split("@")[-1]:
        raise TeamValidationError("Please provide a valid email address.")
    if len(cleaned) > 255:
        raise TeamValidationError("Email address must be 255 characters or fewer.")
    return cleaned


def _ensure_implicit_owner_materialized(
    db: Session,
    workspace_id: uuid.UUID,
) -> None:
    """Ensure active workspace creator users have an explicit OWNER membership row.

    Only called during mutating team operations so read-only GET endpoints never
    mutate state unexpectedly.
    """
    existing_user_ids = set(
        db.scalars(
            select(WorkspaceMembership.user_id).where(
                WorkspaceMembership.workspace_id == workspace_id
            )
        ).all()
    )

    legacy_users = db.scalars(
        select(User).where(
            User.workspace_id == workspace_id,
            User.is_active.is_(True),
        )
    ).all()

    added = False
    for user in legacy_users:
        if user.id in existing_user_ids:
            continue
        db.add(
            WorkspaceMembership(
                workspace_id=workspace_id,
                user_id=user.id,
                role=ROLE_OWNER,
                permissions=default_permissions_for_role(ROLE_OWNER),
                status="active",
                is_owner=True,
                facebook_profile_url=None,
                facebook_profile_verified=False,
                joined_at=ensure_utc(user.created_at) if user.created_at else datetime.now(timezone.utc),
            )
        )
        added = True

    if added:
        try:
            db.flush()
        except IntegrityError:
            db.rollback()


def _count_active_members(db: Session, workspace_id: uuid.UUID) -> int:
    """Count active members across explicit memberships and unmaterialized workspace users."""
    explicit_active_user_ids = set(
        db.scalars(
            select(WorkspaceMembership.user_id).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.status == "active",
            )
        ).all()
    )
    all_membership_user_ids = set(
        db.scalars(
            select(WorkspaceMembership.user_id).where(
                WorkspaceMembership.workspace_id == workspace_id,
            )
        ).all()
    )
    legacy_active_user_ids = set(
        db.scalars(
            select(User.id).where(
                User.workspace_id == workspace_id,
                User.is_active.is_(True),
            )
        ).all()
    )
    unmaterialized_active = legacy_active_user_ids - all_membership_user_ids
    return len(explicit_active_user_ids | unmaterialized_active)


def _count_active_owners(db: Session, workspace_id: uuid.UUID) -> int:
    """Count active OWNER memberships in a workspace."""
    count = db.scalar(
        select(func.count(WorkspaceMembership.id)).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.status == "active",
            (WorkspaceMembership.role == ROLE_OWNER) | (WorkspaceMembership.is_owner.is_(True)),
        )
    )
    return int(count or 0)


def expire_due_invitations(
    db: Session,
    *,
    workspace_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
    commit: bool = False,
) -> int:
    """Mark overdue pending invitations as expired."""
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    stmt = select(WorkspaceInvitation).where(
        WorkspaceInvitation.status == "pending",
        WorkspaceInvitation.expires_at <= ref_now,
    )
    if workspace_id is not None:
        stmt = stmt.where(WorkspaceInvitation.workspace_id == workspace_id)

    due = db.scalars(stmt).all()
    for inv in due:
        inv.status = "expired"

    if due and commit:
        db.commit()
    return len(due)


def _serialize_member_from_membership(m: WorkspaceMembership) -> dict[str, Any]:
    role = normalize_role(m.role)
    return {
        "id": str(m.id),
        "user_id": str(m.user_id),
        "email": m.user.email if m.user is not None else "",
        "full_name": m.user.full_name if m.user is not None else None,
        "role": role,
        "permissions": sanitize_permissions_for_role(role, m.permissions),
        "status": m.status,
        "facebook_profile_url": m.facebook_profile_url,
        "facebook_profile_verified": False,
        "is_owner": bool(m.is_owner or role == ROLE_OWNER),
        "joined_at": ensure_utc(m.joined_at).isoformat() if m.joined_at else None,
    }


def _serialize_implicit_owner_member(user: User) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "user_id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": ROLE_OWNER,
        "permissions": default_permissions_for_role(ROLE_OWNER),
        "status": "active",
        "facebook_profile_url": None,
        "facebook_profile_verified": False,
        "is_owner": True,
        "joined_at": ensure_utc(user.created_at).isoformat() if user.created_at else None,
    }


def serialize_invitation(inv: WorkspaceInvitation) -> dict[str, Any]:
    """Serialize an invitation WITHOUT ever exposing `token_hash`."""
    role = normalize_role(inv.role)
    return {
        "id": str(inv.id),
        "workspace_id": str(inv.workspace_id),
        "email": inv.email,
        "role": role,
        "permissions": sanitize_permissions_for_role(role, inv.permissions),
        "status": inv.status,
        "facebook_profile_url": inv.facebook_profile_url,
        "facebook_profile_verified": False,
        "facebook_profile_note": UNVERIFIED_FB_NOTE if inv.facebook_profile_url else None,
        "invited_by_user_id": str(inv.invited_by_user_id) if inv.invited_by_user_id else None,
        "accepted_by_user_id": str(inv.accepted_by_user_id) if inv.accepted_by_user_id else None,
        "expires_at": ensure_utc(inv.expires_at).isoformat() if inv.expires_at else None,
        "accepted_at": ensure_utc(inv.accepted_at).isoformat() if inv.accepted_at else None,
        "revoked_at": ensure_utc(inv.revoked_at).isoformat() if inv.revoked_at else None,
        "created_at": ensure_utc(inv.created_at).isoformat() if inv.created_at else None,
    }


def _assert_team_manager(ctx: WorkspaceRoleContext) -> None:
    if ctx.role not in (ROLE_OWNER, ROLE_ADMIN) or not has_permission(ctx, "can_manage_team"):
        raise TeamPermissionError(
            "Only workspace OWNER or ADMIN with team management access can perform this action."
        )


def _enforce_team_capacity(
    db: Session,
    workspace_id: uuid.UUID,
) -> None:
    """Enforce plan team_members limit via usage_service + membership count guard."""
    enforce_usage_limit(db, workspace_id, "team_members")

    # Cross-check against active WorkspaceMembership rows so cross-workspace
    # members cannot bypass capacity even if usage_service only counts User rows.
    limit_check = check_usage_limit(db, workspace_id, "team_members")
    if limit_check is not None and limit_check.limit != -1:
        active_members = _count_active_members(db, workspace_id)
        if limit_check.limit == 0 or (active_members + 1) > limit_check.limit:
            raise SubscriptionLimitExceededError(
                metric="team_members",
                used=active_members,
                limit=limit_check.limit,
                plan_name=limit_check.plan_name,
            )


def get_team_overview(
    db: Session,
    ctx: WorkspaceRoleContext,
) -> dict[str, Any]:
    """Return current user's role, permissions, team capacity, and counts."""
    expire_due_invitations(db, workspace_id=ctx.workspace_id, commit=True)

    active_members = _count_active_members(db, ctx.workspace_id)
    pending_invitations = int(
        db.scalar(
            select(func.count(WorkspaceInvitation.id)).where(
                WorkspaceInvitation.workspace_id == ctx.workspace_id,
                WorkspaceInvitation.status == "pending",
            )
        )
        or 0
    )

    limit_check = check_usage_limit(db, ctx.workspace_id, "team_members")
    if limit_check is None:
        used = active_members
        limit = -1
        unlimited = True
        remaining = None
        plan_name = "Default"
    else:
        used = max(active_members, limit_check.used)
        limit = limit_check.limit
        unlimited = limit == -1
        remaining = None if unlimited else max(0, limit - used)
        plan_name = limit_check.plan_name

    return {
        "role": ctx.role,
        "is_owner": ctx.is_owner,
        "permissions": dict(ctx.permissions),
        "capacity": {
            "used": used,
            "limit": limit,
            "remaining": remaining,
            "unlimited": unlimited,
            "plan_name": plan_name,
        },
        "counts": {
            "active_members": active_members,
            "pending_invitations": pending_invitations,
        },
    }


def list_team_members(
    db: Session,
    ctx: WorkspaceRoleContext,
) -> list[dict[str, Any]]:
    """List active and suspended workspace members (incl. implicit workspace creator)."""
    memberships = db.scalars(
        select(WorkspaceMembership)
        .options(joinedload(WorkspaceMembership.user))
        .where(
            WorkspaceMembership.workspace_id == ctx.workspace_id,
            WorkspaceMembership.status != "removed",
        )
        .order_by(WorkspaceMembership.is_owner.desc(), WorkspaceMembership.joined_at.asc())
    ).all()

    all_membership_user_ids = set(
        db.scalars(
            select(WorkspaceMembership.user_id).where(
                WorkspaceMembership.workspace_id == ctx.workspace_id,
            )
        ).all()
    )

    legacy_users = db.scalars(
        select(User)
        .where(
            User.workspace_id == ctx.workspace_id,
            User.is_active.is_(True),
        )
        .order_by(User.created_at.asc())
    ).all()

    items: list[dict[str, Any]] = [
        _serialize_implicit_owner_member(u)
        for u in legacy_users
        if u.id not in all_membership_user_ids
    ]
    items.extend(_serialize_member_from_membership(m) for m in memberships)
    return items


def _find_target_membership(
    db: Session,
    workspace_id: uuid.UUID,
    member_id: uuid.UUID,
) -> WorkspaceMembership:
    membership = db.scalar(
        select(WorkspaceMembership)
        .options(joinedload(WorkspaceMembership.user))
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.id == member_id,
            WorkspaceMembership.status != "removed",
        )
    )
    if membership is not None:
        return membership

    # Support targeting an implicit owner by their user_id after materialization.
    by_user = db.scalar(
        select(WorkspaceMembership)
        .options(joinedload(WorkspaceMembership.user))
        .where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == member_id,
            WorkspaceMembership.status != "removed",
        )
    )
    if by_user is not None:
        return by_user

    raise TeamNotFoundError("Team member not found in this workspace.")


def update_team_member(
    db: Session,
    ctx: WorkspaceRoleContext,
    member_id: uuid.UUID,
    *,
    role: Optional[str] = None,
    permissions: Optional[dict[str, bool]] = None,
    facebook_profile_url: Any = _UNSET,
) -> dict[str, Any]:
    """Update a workspace member's role, permissions, or unverified FB profile URL."""
    _assert_team_manager(ctx)
    _ensure_implicit_owner_materialized(db, ctx.workspace_id)

    target = _find_target_membership(db, ctx.workspace_id, member_id)
    target_is_owner = bool(target.is_owner or target.role == ROLE_OWNER)

    if ctx.role == ROLE_ADMIN and target_is_owner:
        raise TeamPermissionError("ADMIN cannot modify a workspace OWNER.")

    previous_role = normalize_role(target.role)
    next_role = previous_role

    if role is not None:
        try:
            next_role = normalize_role(role)
        except ValueError as exc:
            raise TeamValidationError(str(exc)) from exc

        if ctx.role == ROLE_ADMIN and next_role == ROLE_OWNER:
            raise TeamPermissionError("ADMIN cannot promote a member to OWNER.")
        if target_is_owner and next_role != ROLE_OWNER:
            if _count_active_owners(db, ctx.workspace_id) <= 1:
                raise TeamValidationError("Cannot demote the last workspace owner.")
            target.is_owner = False
        elif next_role == ROLE_OWNER:
            target.is_owner = True

    if facebook_profile_url is not _UNSET:
        target.facebook_profile_url = validate_facebook_profile_url(facebook_profile_url)
        target.facebook_profile_verified = False

    perm_source = permissions if permissions is not None else (
        target.permissions if next_role == previous_role else None
    )
    target.role = next_role
    target.permissions = sanitize_permissions_for_role(next_role, perm_source)

    _record_team_audit_event(
        db,
        workspace_id=ctx.workspace_id,
        event_type="team.member_updated",
        actor_id=ctx.user_id,
        previous_status=previous_role,
        new_status=next_role,
        metadata={
            "member_id": str(target.id),
            "target_user_id": str(target.user_id),
            "role": next_role,
            "permissions_updated": permissions is not None,
            "facebook_profile_verified": False,
        },
    )

    db.commit()
    db.refresh(target)
    return _serialize_member_from_membership(target)


def remove_team_member(
    db: Session,
    ctx: WorkspaceRoleContext,
    member_id: uuid.UUID,
) -> dict[str, Any]:
    """Soft-remove a member from the workspace (blocks removing last OWNER or self-owner)."""
    _assert_team_manager(ctx)
    _ensure_implicit_owner_materialized(db, ctx.workspace_id)

    target = _find_target_membership(db, ctx.workspace_id, member_id)
    target_is_owner = bool(target.is_owner or target.role == ROLE_OWNER)

    if ctx.role == ROLE_ADMIN and target_is_owner:
        raise TeamPermissionError("ADMIN cannot remove a workspace OWNER.")

    if target_is_owner and target.user_id == ctx.user_id:
        raise TeamValidationError("Workspace owner cannot remove themselves.")

    if target_is_owner and _count_active_owners(db, ctx.workspace_id) <= 1:
        raise TeamValidationError("Cannot remove the last workspace owner.")

    prev_status = target.status
    target.status = "removed"
    target.removed_at = datetime.now(timezone.utc)

    _record_team_audit_event(
        db,
        workspace_id=ctx.workspace_id,
        event_type="team.member_removed",
        actor_id=ctx.user_id,
        previous_status=prev_status,
        new_status="removed",
        metadata={
            "member_id": str(target.id),
            "target_user_id": str(target.user_id),
            "role": target.role,
        },
    )

    db.commit()
    return {
        "removed": True,
        "id": str(target.id),
        "user_id": str(target.user_id),
        "status": "removed",
    }


def list_invitations(
    db: Session,
    ctx: WorkspaceRoleContext,
) -> list[dict[str, Any]]:
    """List pending and recent invitations for the workspace (never returns token_hash)."""
    _assert_team_manager(ctx)
    expire_due_invitations(db, workspace_id=ctx.workspace_id, commit=True)

    rows = db.scalars(
        select(WorkspaceInvitation)
        .where(WorkspaceInvitation.workspace_id == ctx.workspace_id)
        .order_by(WorkspaceInvitation.created_at.desc())
        .limit(50)
    ).all()
    return [serialize_invitation(r) for r in rows]


def create_invitation(
    db: Session,
    ctx: WorkspaceRoleContext,
    inviter: User,
    *,
    email: str,
    role: str,
    permissions: Optional[dict[str, bool]] = None,
    facebook_profile_url: Optional[str] = None,
    expires_in_days: int = DEFAULT_INVITE_EXPIRY_DAYS,
) -> dict[str, Any]:
    """Create a pending workspace invitation storing ONLY the SHA-256 token hash."""
    _assert_team_manager(ctx)

    normalized_email = _normalize_email(email)
    if normalized_email == inviter.email.strip().lower():
        raise TeamValidationError("You cannot invite yourself to the workspace.")

    try:
        normalized_role = normalize_role(role)
    except ValueError as exc:
        raise TeamValidationError(str(exc)) from exc

    if normalized_role not in INVITABLE_ROLES:
        raise TeamValidationError(
            "Invitations cannot grant the OWNER role. Allowed roles: ADMIN, MODERATOR, VIEWER."
        )
    if ctx.role == ROLE_ADMIN and normalized_role == ROLE_ADMIN:
        raise TeamPermissionError("Only a workspace OWNER can invite another ADMIN.")

    validated_fb_url = validate_facebook_profile_url(facebook_profile_url)
    effective_perms = sanitize_permissions_for_role(normalized_role, permissions)

    # Enforce active capacity limit early (returns 403 TEAM_MEMBER_LIMIT_REACHED when full).
    _enforce_team_capacity(db, ctx.workspace_id)

    expire_due_invitations(db, workspace_id=ctx.workspace_id, commit=True)

    # Block inviting an already-active member of this workspace.
    existing_member = db.scalar(
        select(WorkspaceMembership)
        .join(User, User.id == WorkspaceMembership.user_id)
        .where(
            WorkspaceMembership.workspace_id == ctx.workspace_id,
            WorkspaceMembership.status == "active",
            func.lower(User.email) == normalized_email,
        )
    )
    if existing_member is not None:
        raise TeamConflictError("This email already belongs to an active member of this workspace.")

    existing_legacy_user = db.scalar(
        select(User).where(
            User.workspace_id == ctx.workspace_id,
            User.is_active.is_(True),
            func.lower(User.email) == normalized_email,
        )
    )
    if existing_legacy_user is not None:
        has_removed = db.scalar(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.workspace_id == ctx.workspace_id,
                WorkspaceMembership.user_id == existing_legacy_user.id,
                WorkspaceMembership.status == "removed",
            )
        )
        if has_removed is None:
            raise TeamConflictError("This email already belongs to an active member of this workspace.")

    # Block duplicate pending invitation for same email + workspace.
    dup_pending = db.scalar(
        select(WorkspaceInvitation.id).where(
            WorkspaceInvitation.workspace_id == ctx.workspace_id,
            func.lower(WorkspaceInvitation.email) == normalized_email,
            WorkspaceInvitation.status == "pending",
        )
    )
    if dup_pending is not None:
        raise TeamConflictError(
            "A pending invitation already exists for this email in this workspace."
        )

    _ensure_implicit_owner_materialized(db, ctx.workspace_id)

    raw_token, token_hash = generate_invite_token()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=max(1, min(int(expires_in_days), 30)))

    invitation = WorkspaceInvitation(
        workspace_id=ctx.workspace_id,
        email=normalized_email,
        role=normalized_role,
        permissions=effective_perms,
        token_hash=token_hash,
        status="pending",
        facebook_profile_url=validated_fb_url,
        facebook_profile_verified=False,
        invited_by_user_id=ctx.user_id,
        expires_at=expires_at,
    )
    db.add(invitation)

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise TeamConflictError(
            "A pending invitation already exists for this email in this workspace."
        ) from exc

    _record_team_audit_event(
        db,
        workspace_id=ctx.workspace_id,
        event_type="team.member_invited",
        actor_id=ctx.user_id,
        previous_status=None,
        new_status="pending",
        metadata={
            "invitation_id": str(invitation.id),
            "email": normalized_email,
            "role": normalized_role,
            "expires_at": expires_at.isoformat(),
            "has_facebook_profile_url": bool(validated_fb_url),
            "facebook_profile_verified": False,
        },
    )

    db.commit()
    db.refresh(invitation)

    frontend_base = get_settings().frontend_url.rstrip("/")
    invite_url = f"{frontend_base}/team/accept-invite?token={raw_token}"

    return {
        "invitation": serialize_invitation(invitation),
        "invite_url": invite_url,
        "invite_token_once": raw_token,
    }


def revoke_invitation(
    db: Session,
    ctx: WorkspaceRoleContext,
    invitation_id: uuid.UUID,
) -> dict[str, Any]:
    """Revoke a pending invitation scoped strictly to the caller's workspace."""
    _assert_team_manager(ctx)

    invitation = db.scalar(
        select(WorkspaceInvitation).where(
            WorkspaceInvitation.id == invitation_id,
            WorkspaceInvitation.workspace_id == ctx.workspace_id,
        )
    )
    if invitation is None:
        raise TeamNotFoundError("Invitation not found in this workspace.")

    if invitation.status != "pending":
        raise TeamConflictError(
            f"Only pending invitations can be revoked (current status: {invitation.status})."
        )

    invitation.status = "revoked"
    invitation.revoked_at = datetime.now(timezone.utc)

    _record_team_audit_event(
        db,
        workspace_id=ctx.workspace_id,
        event_type="team.invitation_revoked",
        actor_id=ctx.user_id,
        previous_status="pending",
        new_status="revoked",
        metadata={
            "invitation_id": str(invitation.id),
            "email": invitation.email,
            "role": invitation.role,
        },
    )

    db.commit()
    db.refresh(invitation)
    return serialize_invitation(invitation)


def accept_invitation(
    db: Session,
    current_user: User,
    raw_token: str,
) -> dict[str, Any]:
    """Explicitly accept a pending workspace invitation as an authenticated user.

    Guards:
    - Token hashed with SHA-256 and verified in constant time.
    - Blocks accepted token reuse (409).
    - Blocks expired or revoked invitations (410).
    - Verifies authenticated user's email matches invited email (403).
    - Enforces TEAM_MEMBER_LIMIT_REACHED BEFORE creating/activating membership (403).
    - Never grants identity verification or Meta Page access from FB profile URL.
    """
    cleaned_token = (raw_token or "").strip()
    if len(cleaned_token) < 16:
        raise TeamValidationError("Invalid invitation token.")

    candidate_hash = hash_invite_token(cleaned_token)
    invitation = db.scalar(
        select(WorkspaceInvitation).where(WorkspaceInvitation.token_hash == candidate_hash)
    )
    if invitation is None or not hmac.compare_digest(invitation.token_hash, candidate_hash):
        raise TeamNotFoundError("Invitation not found or invalid token.")

    if invitation.status == "accepted":
        raise TeamConflictError("This invitation has already been accepted.")
    if invitation.status == "revoked":
        raise TeamInviteGoneError("This invitation has been revoked.")

    now = datetime.now(timezone.utc)
    if invitation.status == "expired" or ensure_utc(invitation.expires_at) <= now:
        if invitation.status != "expired":
            invitation.status = "expired"
            db.commit()
        raise TeamInviteGoneError("This invitation has expired.")

    if invitation.status != "pending":
        raise TeamConflictError("This invitation is no longer pending.")

    user_email = current_user.email.strip().lower()
    if user_email != invitation.email.strip().lower():
        raise TeamPermissionError(
            "This invitation was issued for a different email address. Please sign in with the invited account."
        )

    existing_membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == invitation.workspace_id,
            WorkspaceMembership.user_id == current_user.id,
        )
    )
    if existing_membership is not None and existing_membership.status == "active":
        raise TeamConflictError("You are already an active member of this workspace.")

    if (
        existing_membership is None
        and current_user.workspace_id == invitation.workspace_id
        and current_user.is_active
    ):
        raise TeamConflictError("You are already a member of this workspace.")

    # CRITICAL: enforce TEAM_MEMBER_LIMIT_REACHED BEFORE accepting.
    _enforce_team_capacity(db, invitation.workspace_id)

    _ensure_implicit_owner_materialized(db, invitation.workspace_id)

    role = normalize_role(invitation.role)
    if role == ROLE_OWNER:
        raise TeamValidationError("Invitations cannot grant the OWNER role.")
    perms = sanitize_permissions_for_role(role, invitation.permissions)

    if existing_membership is not None:
        existing_membership.role = role
        existing_membership.permissions = perms
        existing_membership.status = "active"
        existing_membership.is_owner = False
        existing_membership.facebook_profile_url = invitation.facebook_profile_url
        existing_membership.facebook_profile_verified = False
        existing_membership.invited_by_user_id = invitation.invited_by_user_id
        existing_membership.joined_at = now
        existing_membership.removed_at = None
        membership = existing_membership
    else:
        membership = WorkspaceMembership(
            workspace_id=invitation.workspace_id,
            user_id=current_user.id,
            role=role,
            permissions=perms,
            status="active",
            is_owner=False,
            facebook_profile_url=invitation.facebook_profile_url,
            facebook_profile_verified=False,
            invited_by_user_id=invitation.invited_by_user_id,
            joined_at=now,
        )
        db.add(membership)

    invitation.status = "accepted"
    invitation.accepted_by_user_id = current_user.id
    invitation.accepted_at = now

    # Automatically route an invited member into the inviting workspace when their
    # previous personal workspace has no connected Facebook Pages. Their explicit
    # WorkspaceMembership row strictly enforces MODERATOR/ADMIN/VIEWER permissions.
    switched_active_workspace = False
    if current_user.role != "super_admin" and current_user.workspace_id != invitation.workspace_id:
        old_ws_has_pages = db.scalar(
            select(FacebookPage.id)
            .where(
                FacebookPage.workspace_id == current_user.workspace_id,
                FacebookPage.is_connected.is_(True),
            )
            .limit(1)
        )
        if old_ws_has_pages is None:
            current_user.workspace_id = invitation.workspace_id
            switched_active_workspace = True

    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise TeamConflictError("Could not accept invitation due to a concurrent update.") from exc

    _record_team_audit_event(
        db,
        workspace_id=invitation.workspace_id,
        event_type="team.invitation_accepted",
        actor_id=current_user.id,
        previous_status="pending",
        new_status="accepted",
        metadata={
            "invitation_id": str(invitation.id),
            "member_id": str(membership.id),
            "user_id": str(current_user.id),
            "email": invitation.email,
            "role": role,
            "switched_active_workspace": switched_active_workspace,
            "facebook_profile_verified": False,
        },
    )

    db.commit()
    db.refresh(membership)
    db.refresh(invitation)

    # Ensure user relation is loaded for serialization.
    membership.user = current_user

    return {
        "accepted": True,
        "workspace_id": str(invitation.workspace_id),
        "switched_active_workspace": switched_active_workspace,
        "member": _serialize_member_from_membership(membership),
        "invitation": serialize_invitation(invitation),
    }

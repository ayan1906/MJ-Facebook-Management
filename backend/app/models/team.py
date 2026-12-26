from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.workspace import Workspace

# Real JSONB on PostgreSQL (Supabase); portable JSON on SQLite for unit tests.
JSONBType = JSONB().with_variant(JSON(), "sqlite")

TEAM_ROLES: tuple[str, ...] = ("OWNER", "ADMIN", "MODERATOR", "VIEWER")
MEMBERSHIP_STATUSES: tuple[str, ...] = ("active", "suspended", "removed")
INVITATION_STATUSES: tuple[str, ...] = ("pending", "accepted", "revoked", "expired")

PERMISSION_KEYS: tuple[str, ...] = (
    "can_manage_billing",
    "can_manage_team",
    "can_manage_pages",
    "can_manage_ai",
    "can_manage_automation",
    "can_reply_comments",
    "can_reply_messenger",
    "can_view_analytics",
)

ROLE_DEFAULT_PERMISSIONS: dict[str, dict[str, bool]] = {
    "OWNER": {
        "can_manage_billing": True,
        "can_manage_team": True,
        "can_manage_pages": True,
        "can_manage_ai": True,
        "can_manage_automation": True,
        "can_reply_comments": True,
        "can_reply_messenger": True,
        "can_view_analytics": True,
    },
    "ADMIN": {
        "can_manage_billing": False,
        "can_manage_team": True,
        "can_manage_pages": True,
        "can_manage_ai": True,
        "can_manage_automation": True,
        "can_reply_comments": True,
        "can_reply_messenger": True,
        "can_view_analytics": True,
    },
    "MODERATOR": {
        "can_manage_billing": False,
        "can_manage_team": False,
        "can_manage_pages": False,
        "can_manage_ai": False,
        "can_manage_automation": True,
        "can_reply_comments": True,
        "can_reply_messenger": True,
        "can_view_analytics": True,
    },
    "VIEWER": {
        "can_manage_billing": False,
        "can_manage_team": False,
        "can_manage_pages": False,
        "can_manage_ai": False,
        "can_manage_automation": False,
        "can_reply_comments": False,
        "can_reply_messenger": False,
        "can_view_analytics": True,
    },
}


class WorkspaceMembership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-level RBAC membership linking a User to a Workspace.

    Existing workspace creator users without a row here are transparently
    treated as implicit OWNER of their own workspace by app.core.permissions.
    `facebook_profile_url` is strictly an unverified reference string and NEVER
    grants identity verification or Meta Page access.
    """

    __tablename__ = "workspace_memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_memberships_ws_user"),
        CheckConstraint(
            "role IN ('OWNER', 'ADMIN', 'MODERATOR', 'VIEWER')",
            name="ck_workspace_memberships_role",
        ),
        CheckConstraint(
            "status IN ('active', 'suspended', 'removed')",
            name="ck_workspace_memberships_status",
        ),
        Index("ix_workspace_memberships_ws_status", "workspace_id", "status"),
        Index("ix_workspace_memberships_ws_role", "workspace_id", "role"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    role: Mapped[str] = mapped_column(
        String(24),
        default="VIEWER",
        index=True,
        nullable=False,
    )
    permissions: Mapped[dict[str, Any]] = mapped_column(
        JSONBType,
        default=dict,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        default="active",
        index=True,
        nullable=False,
    )
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    facebook_profile_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    facebook_profile_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invited_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    removed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    workspace: Mapped["Workspace"] = relationship("Workspace", foreign_keys=[workspace_id])
    user: Mapped["User"] = relationship("User", foreign_keys=[user_id])
    invited_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[invited_by_user_id])


class WorkspaceInvitation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Pending or historical invitation to join a workspace.

    SECURITY: Stores ONLY the SHA-256 hex digest of `secrets.token_urlsafe(32)`
    in `token_hash`. The raw invitation token is NEVER persisted in the database
    and is returned ONLY once in the POST /api/v1/team/invitations response.
    `facebook_profile_url` is strictly an unverified reference string.
    """

    __tablename__ = "workspace_invitations"
    __table_args__ = (
        CheckConstraint(
            "role IN ('OWNER', 'ADMIN', 'MODERATOR', 'VIEWER')",
            name="ck_workspace_invitations_role",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'revoked', 'expired')",
            name="ck_workspace_invitations_status",
        ),
        Index(
            "uq_workspace_invitations_ws_email_pending",
            "workspace_id",
            "email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_workspace_invitations_ws_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(24), default="MODERATOR", nullable=False)
    permissions: Mapped[dict[str, Any]] = mapped_column(
        JSONBType,
        default=dict,
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        default="pending",
        index=True,
        nullable=False,
    )
    facebook_profile_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    facebook_profile_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invited_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    accepted_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
    )
    accepted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    workspace: Mapped["Workspace"] = relationship("Workspace", foreign_keys=[workspace_id])
    invited_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[invited_by_user_id])
    accepted_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[accepted_by_user_id])

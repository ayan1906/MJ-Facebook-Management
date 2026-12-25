from datetime import datetime
import uuid
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.comment import Comment
    from app.models.messenger import MessengerConversation
    from app.models.workspace import Workspace


class FacebookPage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Connected Facebook Page belonging to a workspace."""

    __tablename__ = "facebook_pages"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    connected_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    fb_page_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    profile_picture_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    encrypted_page_access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    connection_status: Mapped[str] = mapped_column(
        String(32),
        default="connected",
        server_default="connected",
        index=True,
        nullable=False,
    )
    granted_permissions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    available_page_tasks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_connected: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    automation_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    messenger_automation_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )
    connected_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    token_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    data_access_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    token_issued_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    token_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    token_is_valid: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    last_health_check_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    token_last_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    webhook_subscribed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )
    webhook_subscribed_fields: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    webhook_subscribed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    webhook_last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="facebook_pages")
    comments: Mapped[List["Comment"]] = relationship(
        back_populates="facebook_page", cascade="all, delete-orphan"
    )
    conversations: Mapped[List["MessengerConversation"]] = relationship(
        back_populates="facebook_page", cascade="all, delete-orphan"
    )

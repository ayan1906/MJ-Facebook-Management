from datetime import datetime
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.facebook_page import FacebookPage
    from app.models.user import User
    from app.models.workspace import Workspace

SCHEDULED_POST_STATUSES = ("draft", "scheduled", "published", "failed", "cancelled")


class ScheduledPost(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped scheduled Facebook post record.

    Monthly creation quota is enforced atomically against UsageRecord('scheduled_posts').
    """

    __tablename__ = "scheduled_posts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'published', 'failed', 'cancelled')",
            name="ck_scheduled_posts_status",
        ),
        Index("ix_scheduled_posts_ws_scheduled", "workspace_id", "scheduled_for"),
        Index("ix_scheduled_posts_ws_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    facebook_page_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("facebook_pages.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    created_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    title: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    media_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        default="scheduled",
        server_default="scheduled",
        index=True,
        nullable=False,
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    workspace: Mapped["Workspace"] = relationship()
    facebook_page: Mapped[Optional["FacebookPage"]] = relationship()
    created_by: Mapped[Optional["User"]] = relationship(foreign_keys=[created_by_user_id])

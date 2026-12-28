from datetime import datetime
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.facebook_page import FacebookPage
    from app.models.user import User
    from app.models.workspace import Workspace

SCHEDULED_POST_STATUSES = (
    "draft",
    "scheduled",
    "publishing",
    "published",
    "failed",
    "needs_review",
    "cancelled",
)


class ScheduledPost(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped scheduled Facebook post record.

    Monthly creation quota is enforced atomically against UsageRecord('scheduled_posts').
    Worker claims due posts atomically using FOR UPDATE SKIP LOCKED on PostgreSQL.
    """

    __tablename__ = "scheduled_posts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'publishing', 'published', 'failed', 'needs_review', 'cancelled')",
            name="ck_scheduled_posts_status",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_scheduled_posts_attempt_count_nonneg",
        ),
        Index("ix_scheduled_posts_ws_scheduled", "workspace_id", "scheduled_for"),
        Index("ix_scheduled_posts_ws_status", "workspace_id", "status"),
        Index("ix_scheduled_posts_due_poll", "status", "scheduled_for", "next_retry_at"),
        Index(
            "uq_scheduled_posts_meta_post_id",
            "meta_post_id",
            unique=True,
            postgresql_where=text("meta_post_id IS NOT NULL"),
            sqlite_where=text("meta_post_id IS NOT NULL"),
        ),
        Index(
            "uq_scheduled_posts_ws_idempotency_key",
            "workspace_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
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
    meta_post_id: Mapped[Optional[str]] = mapped_column(
        String(128),
        nullable=True,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128),
        nullable=True,
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=True,
    )
    locked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    locked_by: Mapped[Optional[str]] = mapped_column(
        String(128),
        nullable=True,
    )

    workspace: Mapped["Workspace"] = relationship()
    facebook_page: Mapped[Optional["FacebookPage"]] = relationship()
    created_by: Mapped[Optional["User"]] = relationship(foreign_keys=[created_by_user_id])

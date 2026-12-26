from datetime import datetime
import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.facebook_page import FacebookPage
    from app.models.workspace import Workspace


class Comment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Facebook post comment and its auto/manual reply processing state."""

    __tablename__ = "comments"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    facebook_page_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("facebook_pages.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    fb_comment_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    fb_post_id: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    parent_comment_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    post_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    sender_id: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    comment_text: Mapped[str] = mapped_column(Text, nullable=False)
    event_type: Mapped[str] = mapped_column(
        String(32),
        default="add",
        server_default="add",
        nullable=False,
    )
    comment_created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    received_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    matched_rule_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("comment_reply_rules.id", ondelete="SET NULL"),
        nullable=True,
    )
    matched_rule_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    reply_status: Mapped[str] = mapped_column(String(32), default="pending", index=True, nullable=False)
    reply_mode: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    reply_mode_override: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    ai_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ai_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    reply_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meta_reply_id: Mapped[Optional[str]] = mapped_column(
        String(128),
        unique=True,
        index=True,
        nullable=True,
    )
    private_reply_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    private_reply_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    private_reply_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    processed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    is_deleted: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default="false",
        nullable=False,
    )

    workspace: Mapped["Workspace"] = relationship(back_populates="comments")
    facebook_page: Mapped["FacebookPage"] = relationship(back_populates="comments")

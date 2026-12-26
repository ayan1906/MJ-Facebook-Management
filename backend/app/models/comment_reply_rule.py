import uuid
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CommentReplyRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Keyword or post-specific Facebook comment & private-reply rule scoped to a workspace."""

    __tablename__ = "comment_reply_rules"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    facebook_page_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("facebook_pages.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    fb_post_id: Mapped[Optional[str]] = mapped_column(
        String(128),
        index=True,
        nullable=True,
    )
    post_title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    match_type: Mapped[str] = mapped_column(
        String(24),
        default="keyword",
        server_default="keyword",
        nullable=False,
    )
    keyword: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    action_type: Mapped[str] = mapped_column(
        String(32),
        default="comment_reply",
        server_default="comment_reply",
        nullable=False,
    )
    reply_text: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    private_reply_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=100, server_default="100", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        index=True,
        nullable=False,
    )

import uuid
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MessengerReplyRule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Keyword/postback-based Facebook Messenger auto-reply rule scoped to a workspace."""

    __tablename__ = "messenger_reply_rules"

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
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    keyword: Mapped[str] = mapped_column(String(160), index=True, nullable=False)
    reply_text: Mapped[str] = mapped_column(Text, nullable=False)
    match_type: Mapped[str] = mapped_column(
        String(24),
        default="contains",
        server_default="contains",
        nullable=False,
    )
    priority: Mapped[int] = mapped_column(Integer, default=100, server_default="100", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="true",
        index=True,
        nullable=False,
    )

import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workspace import Workspace


class ReplyLog(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Audit log for automated and manual replies across Comments and Messenger."""

    __tablename__ = "reply_logs"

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
    comment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("comments.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    messenger_message_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("messenger_messages.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    platform: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    reply_mode: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    ai_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ai_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    generated_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rule_used: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    meta_reply_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="reply_logs")

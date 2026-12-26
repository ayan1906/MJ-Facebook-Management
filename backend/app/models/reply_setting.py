import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workspace import Workspace


class ReplySetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-workspace auto-reply configuration for Comments and Messenger."""

    __tablename__ = "reply_settings"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    comment_auto_reply: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    messenger_auto_reply: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_comment_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    default_messenger_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ai_reply_mode: Mapped[str] = mapped_column(String(32), default="balanced", nullable=False)
    reply_delay_seconds: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    active_ai_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    comment_reply_mode: Mapped[str] = mapped_column(
        String(24),
        default="auto_reply",
        server_default="auto_reply",
        nullable=False,
    )
    messenger_reply_mode: Mapped[str] = mapped_column(
        String(24),
        default="auto_reply",
        server_default="auto_reply",
        nullable=False,
    )
    comment_ai_instruction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    messenger_ai_instruction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="reply_setting")

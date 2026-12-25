import uuid
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.facebook_page import FacebookPage
    from app.models.workspace import Workspace


class MessengerConversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Facebook Messenger thread between a customer and a connected page."""

    __tablename__ = "messenger_conversations"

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
    fb_thread_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    ai_auto_reply_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="waiting", index=True, nullable=False)
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="conversations")
    facebook_page: Mapped["FacebookPage"] = relationship(back_populates="conversations")
    messages: Mapped[List["MessengerMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class MessengerMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Individual message inside a Messenger conversation."""

    __tablename__ = "messenger_messages"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messenger_conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    sender_type: Mapped[str] = mapped_column(String(32), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_status: Mapped[str] = mapped_column(String(32), default="sent", nullable=False)

    workspace: Mapped["Workspace"] = relationship(back_populates="messages")
    conversation: Mapped["MessengerConversation"] = relationship(back_populates="messages")

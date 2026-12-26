import uuid
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.facebook_page import FacebookPage
    from app.models.workspace import Workspace


class MessengerConversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Facebook Messenger thread between a customer (PSID) and a connected page."""

    __tablename__ = "messenger_conversations"
    __table_args__ = (
        UniqueConstraint("facebook_page_id", "psid", name="uq_messenger_conv_page_psid"),
        Index("ix_messenger_conv_ws_last_msg", "workspace_id", "last_message_at"),
    )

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
    psid: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    ai_auto_reply_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reply_mode_override: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="waiting", index=True, nullable=False)
    unread_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_message_preview: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_customer_message_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_read_watermark: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    last_delivery_watermark: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="conversations")
    facebook_page: Mapped["FacebookPage"] = relationship(back_populates="conversations")
    messages: Mapped[List["MessengerMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class MessengerMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Individual incoming or outgoing message inside a Messenger conversation."""

    __tablename__ = "messenger_messages"
    __table_args__ = (
        Index("ix_messenger_msg_conv_ts", "conversation_id", "event_timestamp", "created_at"),
    )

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
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messenger_conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    meta_message_id: Mapped[Optional[str]] = mapped_column(
        String(255), unique=True, index=True, nullable=True
    )
    sender_type: Mapped[str] = mapped_column(String(32), nullable=False)
    message_type: Mapped[str] = mapped_column(
        String(32), default="text", server_default="text", nullable=False
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    postback_payload: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    attachments_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reply_mode: Mapped[str] = mapped_column(
        String(16), default="incoming", server_default="incoming", nullable=False
    )
    ai_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ai_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    matched_rule_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("messenger_reply_rules.id", ondelete="SET NULL"),
        nullable=True,
    )
    matched_rule_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    delivery_status: Mapped[str] = mapped_column(String(32), default="sent", nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    event_timestamp: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    workspace: Mapped["Workspace"] = relationship(back_populates="messages")
    conversation: Mapped["MessengerConversation"] = relationship(back_populates="messages")

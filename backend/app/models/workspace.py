from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.ai_config import WorkspaceAICredential
    from app.models.billing import (
        BillingPayment,
        Invoice,
        SubscriptionEvent,
        UsageRecord,
        WorkspaceSubscription,
    )
    from app.models.comment import Comment
    from app.models.facebook_page import FacebookPage
    from app.models.knowledge import KnowledgeItem
    from app.models.messenger import MessengerConversation, MessengerMessage
    from app.models.reply_log import ReplyLog
    from app.models.reply_setting import ReplySetting
    from app.models.subscription import Subscription
    from app.models.user import User


class Workspace(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Multi-tenant workspace owning pages, settings, knowledge, and subscriptions."""

    __tablename__ = "workspaces"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[Optional[str]] = mapped_column(String(120), unique=True, index=True, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        default="active",
        index=True,
        nullable=False,
    )

    users: Mapped[List["User"]] = relationship(back_populates="workspace", cascade="all, delete-orphan")
    facebook_pages: Mapped[List["FacebookPage"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    comments: Mapped[List["Comment"]] = relationship(back_populates="workspace", cascade="all, delete-orphan")
    conversations: Mapped[List["MessengerConversation"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    messages: Mapped[List["MessengerMessage"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    reply_logs: Mapped[List["ReplyLog"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    knowledge_items: Mapped[List["KnowledgeItem"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    reply_setting: Mapped[Optional["ReplySetting"]] = relationship(
        back_populates="workspace", uselist=False, cascade="all, delete-orphan"
    )
    subscription: Mapped[Optional["Subscription"]] = relationship(
        back_populates="workspace", uselist=False, cascade="all, delete-orphan"
    )
    ai_credentials: Mapped[List["WorkspaceAICredential"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    workspace_subscriptions: Mapped[List["WorkspaceSubscription"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    billing_payments: Mapped[List["BillingPayment"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    usage_records: Mapped[List["UsageRecord"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    subscription_events: Mapped[List["SubscriptionEvent"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    invoices: Mapped[List["Invoice"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )

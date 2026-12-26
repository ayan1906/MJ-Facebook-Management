from datetime import datetime
import uuid
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class CustomerContact(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped customer lead/contact extracted from Messenger or Comments."""

    __tablename__ = "customer_contacts"
    __table_args__ = (
        Index("ix_customer_contacts_ws_page_ext", "workspace_id", "facebook_page_id", "external_user_id"),
        Index("ix_customer_contacts_ws_phone", "workspace_id", "phone"),
        Index("ix_customer_contacts_ws_email", "workspace_id", "email"),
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
    external_user_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_channel: Mapped[str] = mapped_column(String(24), default="messenger", nullable=False)
    source_ref_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    lead_status: Mapped[str] = mapped_column(String(24), default="new", index=True, nullable=False)
    tags_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_contacted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

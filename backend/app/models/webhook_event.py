from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MetaWebhookEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable log of received Meta webhook events for deduplication and safe async processing."""

    __tablename__ = "meta_webhook_events"

    event_key: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    fb_page_id: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    verb: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32),
        default="accepted",
        server_default="accepted",
        index=True,
        nullable=False,
    )
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

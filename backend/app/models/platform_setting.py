import uuid
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PlatformSetting(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Global platform configuration managed by Super Admin."""

    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(64), unique=True, default="global", nullable=False)
    maintenance_mode: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    allow_new_registrations: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    default_plan_code: Mapped[str] = mapped_column(String(64), default="free", nullable=False)
    updated_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

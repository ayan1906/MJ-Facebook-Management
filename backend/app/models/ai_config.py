from datetime import datetime
import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workspace import Workspace


class WorkspaceAICredential(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Encrypted per-workspace AI provider credential (gemini, openrouter, openai, xkiro)."""

    __tablename__ = "workspace_ai_credentials"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider", name="uq_workspace_ai_provider"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    encrypted_api_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    key_last4: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    selected_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    last_tested_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_test_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    last_test_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="ai_credentials")

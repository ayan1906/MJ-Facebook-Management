import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workspace import Workspace


class KnowledgeItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace knowledge base entry (business info, product, or FAQ)."""

    __tablename__ = "knowledge_items"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    category: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    price_label: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="knowledge_items")

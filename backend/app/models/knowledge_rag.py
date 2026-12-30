from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.knowledge import KnowledgeItem
    from app.models.user import User
    from app.models.workspace import Workspace

JSONBType = JSONB().with_variant(JSON(), "sqlite")

KNOWLEDGE_CATEGORIES: tuple[str, ...] = (
    "shop_info",
    "address_contact",
    "products",
    "delivery",
    "returns",
    "faqs",
    "custom",
)
DOCUMENT_STATUSES: tuple[str, ...] = ("pending", "processing", "completed", "failed")
CHUNK_SOURCE_TYPES: tuple[str, ...] = ("manual", "pdf")


class KnowledgeDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped uploaded PDF document for private RAG indexing."""

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_knowledge_documents_status",
        ),
        CheckConstraint("file_size_bytes > 0", name="ck_knowledge_documents_size_pos"),
        CheckConstraint("chunk_count >= 0", name="ck_knowledge_documents_chunk_nonneg"),
        Index("ix_knowledge_documents_ws_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_by_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(
        String(80), default="application/pdf", server_default="application/pdf", nullable=False
    )
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", index=True, nullable=False
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    chunk_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    embedding_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    embedding_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    indexed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    workspace: Mapped["Workspace"] = relationship()
    created_by: Mapped[Optional["User"]] = relationship(foreign_keys=[created_by_user_id])


class KnowledgeChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped text chunk + embedding vector for manual and PDF RAG retrieval."""

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('manual', 'pdf')",
            name="ck_knowledge_chunks_source_type",
        ),
        CheckConstraint("chunk_index >= 0", name="ck_knowledge_chunks_index_nonneg"),
        Index("ix_knowledge_chunks_ws_source", "workspace_id", "source_type"),
        Index("ix_knowledge_chunks_ws_model", "workspace_id", "embedding_provider", "embedding_model"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    source_type: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    knowledge_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("knowledge_items.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    category: Mapped[str] = mapped_column(String(32), default="custom", server_default="custom", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    embedding_model: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    embedding_dim: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    embedding_json: Mapped[Optional[list[float]]] = mapped_column(JSONBType, nullable=True)

    workspace: Mapped["Workspace"] = relationship()
    knowledge_item: Mapped[Optional["KnowledgeItem"]] = relationship()
    document: Mapped[Optional["KnowledgeDocument"]] = relationship()

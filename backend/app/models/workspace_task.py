from datetime import date, datetime
from typing import TYPE_CHECKING, Optional
import uuid

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.workspace import Workspace

TASK_STATUSES: tuple[str, ...] = ("todo", "in_progress", "completed")
TASK_PRIORITIES: tuple[str, ...] = ("low", "medium", "high")


class WorkspaceTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace-scoped team task and customer follow-up record."""

    __tablename__ = "workspace_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('todo', 'in_progress', 'completed')",
            name="ck_workspace_tasks_status",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high')",
            name="ck_workspace_tasks_priority",
        ),
        Index("ix_workspace_tasks_ws_status", "workspace_id", "status"),
        Index("ix_workspace_tasks_ws_due", "workspace_id", "due_date"),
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
    assignee_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24),
        default="todo",
        server_default="todo",
        index=True,
        nullable=False,
    )
    priority: Mapped[str] = mapped_column(
        String(16),
        default="medium",
        server_default="medium",
        index=True,
        nullable=False,
    )
    related_customer: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    due_date: Mapped[Optional[date]] = mapped_column(Date, index=True, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    workspace: Mapped["Workspace"] = relationship()
    created_by: Mapped[Optional["User"]] = relationship(foreign_keys=[created_by_user_id])
    assignee: Mapped[Optional["User"]] = relationship(foreign_keys=[assignee_user_id])

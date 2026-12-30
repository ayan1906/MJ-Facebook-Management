"""Phase 19: workspace_tasks table for real-time Tasks & Assignments.

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-30 19:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b4c5d6e7f8a9"
down_revision: Union[str, Sequence[str], None] = "a3b4c5d6e7f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "workspace_tasks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("assignee_user_id", sa.UUID(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="todo", nullable=False),
        sa.Column("priority", sa.String(length=16), server_default="medium", nullable=False),
        sa.Column("related_customer", sa.String(length=160), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('todo', 'in_progress', 'completed')", name="ck_workspace_tasks_status"),
        sa.CheckConstraint("priority IN ('low', 'medium', 'high')", name="ck_workspace_tasks_priority"),
        sa.ForeignKeyConstraint(["assignee_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_workspace_tasks_assignee_user_id", "workspace_tasks", ["assignee_user_id"])
    op.create_index("ix_workspace_tasks_created_by_user_id", "workspace_tasks", ["created_by_user_id"])
    op.create_index("ix_workspace_tasks_due_date", "workspace_tasks", ["due_date"])
    op.create_index("ix_workspace_tasks_priority", "workspace_tasks", ["priority"])
    op.create_index("ix_workspace_tasks_status", "workspace_tasks", ["status"])
    op.create_index("ix_workspace_tasks_workspace_id", "workspace_tasks", ["workspace_id"])
    op.create_index("ix_workspace_tasks_ws_due", "workspace_tasks", ["workspace_id", "due_date"])
    op.create_index("ix_workspace_tasks_ws_status", "workspace_tasks", ["workspace_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_workspace_tasks_ws_status", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_ws_due", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_workspace_id", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_status", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_priority", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_due_date", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_created_by_user_id", table_name="workspace_tasks")
    op.drop_index("ix_workspace_tasks_assignee_user_id", table_name="workspace_tasks")
    op.drop_table("workspace_tasks")

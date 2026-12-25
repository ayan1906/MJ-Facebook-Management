"""phase_06_performance_indexes

Revision ID: c4e91a8f2d03
Revises: 587dc83d9ceb
Create Date: 2026-12-20 11:08:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "c4e91a8f2d03"
down_revision: Union[str, Sequence[str], None] = "587dc83d9ceb"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add indexes for fast admin pagination, filtering, and analytics."""
    op.create_index("ix_users_created_at", "users", ["created_at"], unique=False)
    op.create_index("ix_workspaces_created_at", "workspaces", ["created_at"], unique=False)
    op.create_index(
        "ix_facebook_pages_conn_auto",
        "facebook_pages",
        ["is_connected", "automation_enabled"],
        unique=False,
    )
    op.create_index(
        "ix_reply_logs_platform_status",
        "reply_logs",
        ["platform", "status"],
        unique=False,
    )
    op.create_index("ix_reply_logs_created_at", "reply_logs", ["created_at"], unique=False)
    op.create_index(
        "ix_admin_audit_logs_created_at",
        "admin_audit_logs",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop performance indexes."""
    op.drop_index("ix_admin_audit_logs_created_at", table_name="admin_audit_logs")
    op.drop_index("ix_reply_logs_created_at", table_name="reply_logs")
    op.drop_index("ix_reply_logs_platform_status", table_name="reply_logs")
    op.drop_index("ix_facebook_pages_conn_auto", table_name="facebook_pages")
    op.drop_index("ix_workspaces_created_at", table_name="workspaces")
    op.drop_index("ix_users_created_at", table_name="users")

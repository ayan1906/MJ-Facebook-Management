"""phase 15 scheduled posts

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-12-26 22:35:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "d0e1f2a3b4c5"
down_revision: Union[str, Sequence[str], None] = "c9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create workspace-scoped scheduled_posts table (additive only)."""
    op.create_table(
        "scheduled_posts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("facebook_page_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=160), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("media_url", sa.String(length=500), nullable=True),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="scheduled", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'scheduled', 'published', 'failed', 'cancelled')",
            name="ck_scheduled_posts_status",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["facebook_page_id"], ["facebook_pages.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_scheduled_posts_workspace_id", "scheduled_posts", ["workspace_id"])
    op.create_index("ix_scheduled_posts_facebook_page_id", "scheduled_posts", ["facebook_page_id"])
    op.create_index("ix_scheduled_posts_created_by_user_id", "scheduled_posts", ["created_by_user_id"])
    op.create_index("ix_scheduled_posts_scheduled_for", "scheduled_posts", ["scheduled_for"])
    op.create_index("ix_scheduled_posts_status", "scheduled_posts", ["status"])
    op.create_index(
        "ix_scheduled_posts_ws_scheduled",
        "scheduled_posts",
        ["workspace_id", "scheduled_for"],
    )
    op.create_index(
        "ix_scheduled_posts_ws_status",
        "scheduled_posts",
        ["workspace_id", "status"],
    )


def downgrade() -> None:
    """Drop scheduled_posts table and indexes."""
    op.drop_index("ix_scheduled_posts_ws_status", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_ws_scheduled", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_status", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_scheduled_for", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_created_by_user_id", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_facebook_page_id", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_workspace_id", table_name="scheduled_posts")
    op.drop_table("scheduled_posts")

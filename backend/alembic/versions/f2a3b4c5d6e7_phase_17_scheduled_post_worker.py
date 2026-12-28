"""Phase 17: scheduled post worker tracking columns and safe status states.

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-28 19:40:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, Sequence[str], None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_STATUS_CHECK = "status IN ('draft', 'scheduled', 'published', 'failed', 'cancelled')"
NEW_STATUS_CHECK = (
    "status IN ('draft', 'scheduled', 'publishing', 'published', 'failed', 'needs_review', 'cancelled')"
)


def upgrade() -> None:
    op.add_column("scheduled_posts", sa.Column("meta_post_id", sa.String(length=128), nullable=True))
    op.add_column(
        "scheduled_posts",
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "scheduled_posts",
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "scheduled_posts",
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("scheduled_posts", sa.Column("locked_by", sa.String(length=128), nullable=True))

    op.create_index("ix_scheduled_posts_meta_post_id", "scheduled_posts", ["meta_post_id"])
    op.create_index("ix_scheduled_posts_next_retry_at", "scheduled_posts", ["next_retry_at"])
    op.create_index(
        "ix_scheduled_posts_due_poll",
        "scheduled_posts",
        ["status", "scheduled_for", "next_retry_at"],
    )

    op.drop_constraint("ck_scheduled_posts_status", "scheduled_posts", type_="check")
    op.create_check_constraint("ck_scheduled_posts_status", "scheduled_posts", NEW_STATUS_CHECK)


def downgrade() -> None:
    op.drop_constraint("ck_scheduled_posts_status", "scheduled_posts", type_="check")
    op.create_check_constraint("ck_scheduled_posts_status", "scheduled_posts", OLD_STATUS_CHECK)

    op.drop_index("ix_scheduled_posts_due_poll", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_next_retry_at", table_name="scheduled_posts")
    op.drop_index("ix_scheduled_posts_meta_post_id", table_name="scheduled_posts")

    op.drop_column("scheduled_posts", "locked_by")
    op.drop_column("scheduled_posts", "locked_at")
    op.drop_column("scheduled_posts", "next_retry_at")
    op.drop_column("scheduled_posts", "attempt_count")
    op.drop_column("scheduled_posts", "meta_post_id")

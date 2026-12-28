"""Phase 18: partial unique meta_post_id, publish idempotency key, attempt_count check.

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-12-28 21:45:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a3b4c5d6e7f8"
down_revision: Union[str, Sequence[str], None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "scheduled_posts",
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
    )

    op.drop_index("ix_scheduled_posts_meta_post_id", table_name="scheduled_posts")
    op.create_index(
        "uq_scheduled_posts_meta_post_id",
        "scheduled_posts",
        ["meta_post_id"],
        unique=True,
        postgresql_where=sa.text("meta_post_id IS NOT NULL"),
        sqlite_where=sa.text("meta_post_id IS NOT NULL"),
    )
    op.create_index(
        "uq_scheduled_posts_ws_idempotency_key",
        "scheduled_posts",
        ["workspace_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_scheduled_posts_attempt_count_nonneg",
        "scheduled_posts",
        "attempt_count >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_scheduled_posts_attempt_count_nonneg",
        "scheduled_posts",
        type_="check",
    )
    op.drop_index("uq_scheduled_posts_ws_idempotency_key", table_name="scheduled_posts")
    op.drop_index("uq_scheduled_posts_meta_post_id", table_name="scheduled_posts")
    op.create_index("ix_scheduled_posts_meta_post_id", "scheduled_posts", ["meta_post_id"])
    op.drop_column("scheduled_posts", "idempotency_key")

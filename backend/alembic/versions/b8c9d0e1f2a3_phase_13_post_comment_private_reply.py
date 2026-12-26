"""phase 13 post specific comment and private reply rules

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-26 19:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add post-specific targeting and private reply columns additively."""
    op.add_column("comment_reply_rules", sa.Column("fb_post_id", sa.String(length=128), nullable=True))
    op.add_column("comment_reply_rules", sa.Column("post_title", sa.String(length=255), nullable=True))
    op.add_column(
        "comment_reply_rules",
        sa.Column("match_type", sa.String(length=24), server_default="keyword", nullable=False),
    )
    op.add_column(
        "comment_reply_rules",
        sa.Column("action_type", sa.String(length=32), server_default="comment_reply", nullable=False),
    )
    op.add_column("comment_reply_rules", sa.Column("private_reply_text", sa.Text(), nullable=True))
    op.create_index("ix_comment_reply_rules_fb_post_id", "comment_reply_rules", ["fb_post_id"])

    op.add_column("comments", sa.Column("private_reply_status", sa.String(length=24), nullable=True))
    op.add_column("comments", sa.Column("private_reply_id", sa.String(length=128), nullable=True))
    op.add_column("comments", sa.Column("private_reply_error", sa.Text(), nullable=True))


def downgrade() -> None:
    """Drop post-specific targeting and private reply columns."""
    op.drop_column("comments", "private_reply_error")
    op.drop_column("comments", "private_reply_id")
    op.drop_column("comments", "private_reply_status")

    op.drop_index("ix_comment_reply_rules_fb_post_id", table_name="comment_reply_rules")
    op.drop_column("comment_reply_rules", "private_reply_text")
    op.drop_column("comment_reply_rules", "action_type")
    op.drop_column("comment_reply_rules", "match_type")
    op.drop_column("comment_reply_rules", "post_title")
    op.drop_column("comment_reply_rules", "fb_post_id")

"""phase 08 comment auto reply

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-25 15:25:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create comment_reply_rules and meta_webhook_events, extend pages/comments/reply_logs."""
    # 1. Extend facebook_pages with webhook subscription fields
    op.add_column(
        "facebook_pages",
        sa.Column(
            "webhook_subscribed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "facebook_pages",
        sa.Column("webhook_subscribed_fields", sa.Text(), nullable=True),
    )
    op.add_column(
        "facebook_pages",
        sa.Column("webhook_subscribed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "facebook_pages",
        sa.Column("webhook_last_error", sa.Text(), nullable=True),
    )

    # 2. Create comment_reply_rules
    op.create_table(
        "comment_reply_rules",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("facebook_page_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("keyword", sa.String(length=160), nullable=False),
        sa.Column("reply_text", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["facebook_page_id"], ["facebook_pages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_comment_reply_rules_workspace_id", "comment_reply_rules", ["workspace_id"])
    op.create_index("ix_comment_reply_rules_facebook_page_id", "comment_reply_rules", ["facebook_page_id"])
    op.create_index("ix_comment_reply_rules_keyword", "comment_reply_rules", ["keyword"])
    op.create_index("ix_comment_reply_rules_is_enabled", "comment_reply_rules", ["is_enabled"])

    # 3. Create meta_webhook_events
    op.create_table(
        "meta_webhook_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("event_key", sa.String(length=255), nullable=False),
        sa.Column("fb_page_id", sa.String(length=128), nullable=True),
        sa.Column("field", sa.String(length=64), nullable=False),
        sa.Column("verb", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="accepted"),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_key"),
    )
    op.create_index("ix_meta_webhook_events_event_key", "meta_webhook_events", ["event_key"], unique=True)
    op.create_index("ix_meta_webhook_events_fb_page_id", "meta_webhook_events", ["fb_page_id"])
    op.create_index("ix_meta_webhook_events_status", "meta_webhook_events", ["status"])

    # 4. Extend comments
    op.add_column("comments", sa.Column("parent_comment_id", sa.String(length=128), nullable=True))
    op.add_column("comments", sa.Column("sender_id", sa.String(length=128), nullable=True))
    op.add_column(
        "comments",
        sa.Column("event_type", sa.String(length=32), nullable=False, server_default="add"),
    )
    op.add_column("comments", sa.Column("comment_created_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("comments", sa.Column("received_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("comments", sa.Column("matched_rule_id", sa.UUID(), nullable=True))
    op.add_column("comments", sa.Column("matched_rule_name", sa.String(length=120), nullable=True))
    op.add_column("comments", sa.Column("meta_reply_id", sa.String(length=128), nullable=True))
    op.add_column("comments", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column(
        "comments",
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("comments", sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "comments",
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index("ix_comments_sender_id", "comments", ["sender_id"])
    op.create_index("ix_comments_meta_reply_id", "comments", ["meta_reply_id"], unique=True)
    op.create_foreign_key(
        "fk_comments_matched_rule_id",
        "comments",
        "comment_reply_rules",
        ["matched_rule_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 5. Extend reply_logs
    op.add_column("reply_logs", sa.Column("facebook_page_id", sa.UUID(), nullable=True))
    op.add_column("reply_logs", sa.Column("comment_id", sa.UUID(), nullable=True))
    op.add_column("reply_logs", sa.Column("rule_used", sa.String(length=120), nullable=True))
    op.add_column("reply_logs", sa.Column("meta_reply_id", sa.String(length=128), nullable=True))
    op.create_index("ix_reply_logs_facebook_page_id", "reply_logs", ["facebook_page_id"])
    op.create_index("ix_reply_logs_comment_id", "reply_logs", ["comment_id"])
    op.create_foreign_key(
        "fk_reply_logs_facebook_page_id",
        "reply_logs",
        "facebook_pages",
        ["facebook_page_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_reply_logs_comment_id",
        "reply_logs",
        "comments",
        ["comment_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Revert Phase 08 comment auto-reply schema changes."""
    op.drop_constraint("fk_reply_logs_comment_id", "reply_logs", type_="foreignkey")
    op.drop_constraint("fk_reply_logs_facebook_page_id", "reply_logs", type_="foreignkey")
    op.drop_index("ix_reply_logs_comment_id", table_name="reply_logs")
    op.drop_index("ix_reply_logs_facebook_page_id", table_name="reply_logs")
    op.drop_column("reply_logs", "meta_reply_id")
    op.drop_column("reply_logs", "rule_used")
    op.drop_column("reply_logs", "comment_id")
    op.drop_column("reply_logs", "facebook_page_id")

    op.drop_constraint("fk_comments_matched_rule_id", "comments", type_="foreignkey")
    op.drop_index("ix_comments_meta_reply_id", table_name="comments")
    op.drop_index("ix_comments_sender_id", table_name="comments")
    op.drop_column("comments", "is_deleted")
    op.drop_column("comments", "processed_at")
    op.drop_column("comments", "retry_count")
    op.drop_column("comments", "error_message")
    op.drop_column("comments", "meta_reply_id")
    op.drop_column("comments", "matched_rule_name")
    op.drop_column("comments", "matched_rule_id")
    op.drop_column("comments", "received_at")
    op.drop_column("comments", "comment_created_at")
    op.drop_column("comments", "event_type")
    op.drop_column("comments", "sender_id")
    op.drop_column("comments", "parent_comment_id")

    op.drop_index("ix_meta_webhook_events_status", table_name="meta_webhook_events")
    op.drop_index("ix_meta_webhook_events_fb_page_id", table_name="meta_webhook_events")
    op.drop_index("ix_meta_webhook_events_event_key", table_name="meta_webhook_events")
    op.drop_table("meta_webhook_events")

    op.drop_index("ix_comment_reply_rules_is_enabled", table_name="comment_reply_rules")
    op.drop_index("ix_comment_reply_rules_keyword", table_name="comment_reply_rules")
    op.drop_index("ix_comment_reply_rules_facebook_page_id", table_name="comment_reply_rules")
    op.drop_index("ix_comment_reply_rules_workspace_id", table_name="comment_reply_rules")
    op.drop_table("comment_reply_rules")

    op.drop_column("facebook_pages", "webhook_last_error")
    op.drop_column("facebook_pages", "webhook_subscribed_at")
    op.drop_column("facebook_pages", "webhook_subscribed_fields")
    op.drop_column("facebook_pages", "webhook_subscribed")

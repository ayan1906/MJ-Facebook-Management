"""phase 09 messenger auto reply

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-25 21:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Additive schema changes for Facebook Messenger Auto Reply."""
    # 1. Extend facebook_pages with independent Messenger automation toggle
    op.add_column(
        "facebook_pages",
        sa.Column(
            "messenger_automation_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    # 2. Create messenger_reply_rules table
    op.create_table(
        "messenger_reply_rules",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("facebook_page_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("keyword", sa.String(length=160), nullable=False),
        sa.Column("reply_text", sa.Text(), nullable=False),
        sa.Column("match_type", sa.String(length=24), nullable=False, server_default="contains"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["facebook_page_id"], ["facebook_pages.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_messenger_reply_rules_workspace_id", "messenger_reply_rules", ["workspace_id"])
    op.create_index(
        "ix_messenger_reply_rules_facebook_page_id", "messenger_reply_rules", ["facebook_page_id"]
    )
    op.create_index("ix_messenger_reply_rules_keyword", "messenger_reply_rules", ["keyword"])
    op.create_index("ix_messenger_reply_rules_is_enabled", "messenger_reply_rules", ["is_enabled"])

    # 3. Extend messenger_conversations (additive nullable/defaulted columns)
    op.add_column("messenger_conversations", sa.Column("psid", sa.String(length=128), nullable=True))
    op.add_column(
        "messenger_conversations",
        sa.Column("unread_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "messenger_conversations",
        sa.Column("last_message_preview", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "messenger_conversations",
        sa.Column("last_customer_message_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "messenger_conversations",
        sa.Column("last_read_watermark", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "messenger_conversations",
        sa.Column("last_delivery_watermark", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_messenger_conversations_psid", "messenger_conversations", ["psid"])
    op.create_unique_constraint(
        "uq_messenger_conv_page_psid",
        "messenger_conversations",
        ["facebook_page_id", "psid"],
    )
    op.create_index(
        "ix_messenger_conv_ws_last_msg",
        "messenger_conversations",
        ["workspace_id", "last_message_at"],
    )

    # 4. Extend messenger_messages (additive nullable/defaulted columns)
    op.add_column("messenger_messages", sa.Column("facebook_page_id", sa.UUID(), nullable=True))
    op.add_column("messenger_messages", sa.Column("meta_message_id", sa.String(length=255), nullable=True))
    op.add_column(
        "messenger_messages",
        sa.Column("message_type", sa.String(length=32), nullable=False, server_default="text"),
    )
    op.add_column("messenger_messages", sa.Column("postback_payload", sa.Text(), nullable=True))
    op.add_column("messenger_messages", sa.Column("attachments_json", sa.Text(), nullable=True))
    op.add_column(
        "messenger_messages",
        sa.Column("reply_mode", sa.String(length=16), nullable=False, server_default="incoming"),
    )
    op.add_column("messenger_messages", sa.Column("matched_rule_id", sa.UUID(), nullable=True))
    op.add_column("messenger_messages", sa.Column("matched_rule_name", sa.String(length=120), nullable=True))
    op.add_column("messenger_messages", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column(
        "messenger_messages",
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "messenger_messages",
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_messenger_messages_facebook_page_id", "messenger_messages", ["facebook_page_id"]
    )
    op.create_index(
        "ix_messenger_messages_meta_message_id",
        "messenger_messages",
        ["meta_message_id"],
        unique=True,
    )
    op.create_index(
        "ix_messenger_msg_conv_ts",
        "messenger_messages",
        ["conversation_id", "event_timestamp", "created_at"],
    )
    op.create_foreign_key(
        "fk_messenger_messages_facebook_page_id",
        "messenger_messages",
        "facebook_pages",
        ["facebook_page_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_messenger_messages_matched_rule_id",
        "messenger_messages",
        "messenger_reply_rules",
        ["matched_rule_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # 5. Extend reply_logs with optional messenger_message_id FK
    op.add_column("reply_logs", sa.Column("messenger_message_id", sa.UUID(), nullable=True))
    op.create_index("ix_reply_logs_messenger_message_id", "reply_logs", ["messenger_message_id"])
    op.create_foreign_key(
        "fk_reply_logs_messenger_message_id",
        "reply_logs",
        "messenger_messages",
        ["messenger_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Revert Phase 09 messenger auto-reply schema changes."""
    op.drop_constraint("fk_reply_logs_messenger_message_id", "reply_logs", type_="foreignkey")
    op.drop_index("ix_reply_logs_messenger_message_id", table_name="reply_logs")
    op.drop_column("reply_logs", "messenger_message_id")

    op.drop_constraint("fk_messenger_messages_matched_rule_id", "messenger_messages", type_="foreignkey")
    op.drop_constraint("fk_messenger_messages_facebook_page_id", "messenger_messages", type_="foreignkey")
    op.drop_index("ix_messenger_msg_conv_ts", table_name="messenger_messages")
    op.drop_index("ix_messenger_messages_meta_message_id", table_name="messenger_messages")
    op.drop_index("ix_messenger_messages_facebook_page_id", table_name="messenger_messages")
    op.drop_column("messenger_messages", "event_timestamp")
    op.drop_column("messenger_messages", "retry_count")
    op.drop_column("messenger_messages", "error_message")
    op.drop_column("messenger_messages", "matched_rule_name")
    op.drop_column("messenger_messages", "matched_rule_id")
    op.drop_column("messenger_messages", "reply_mode")
    op.drop_column("messenger_messages", "attachments_json")
    op.drop_column("messenger_messages", "postback_payload")
    op.drop_column("messenger_messages", "message_type")
    op.drop_column("messenger_messages", "meta_message_id")
    op.drop_column("messenger_messages", "facebook_page_id")

    op.drop_index("ix_messenger_conv_ws_last_msg", table_name="messenger_conversations")
    op.drop_constraint("uq_messenger_conv_page_psid", "messenger_conversations", type_="unique")
    op.drop_index("ix_messenger_conversations_psid", table_name="messenger_conversations")
    op.drop_column("messenger_conversations", "last_delivery_watermark")
    op.drop_column("messenger_conversations", "last_read_watermark")
    op.drop_column("messenger_conversations", "last_customer_message_at")
    op.drop_column("messenger_conversations", "last_message_preview")
    op.drop_column("messenger_conversations", "unread_count")
    op.drop_column("messenger_conversations", "psid")

    op.drop_index("ix_messenger_reply_rules_is_enabled", table_name="messenger_reply_rules")
    op.drop_index("ix_messenger_reply_rules_keyword", table_name="messenger_reply_rules")
    op.drop_index("ix_messenger_reply_rules_facebook_page_id", table_name="messenger_reply_rules")
    op.drop_index("ix_messenger_reply_rules_workspace_id", table_name="messenger_reply_rules")
    op.drop_table("messenger_reply_rules")

    op.drop_column("facebook_pages", "messenger_automation_enabled")

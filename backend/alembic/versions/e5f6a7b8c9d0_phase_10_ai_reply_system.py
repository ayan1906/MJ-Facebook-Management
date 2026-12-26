"""phase 10 ai reply system

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-25 21:42:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Additive schema changes for per-workspace AI reply providers and channel modes."""
    # 1. Create workspace_ai_credentials
    op.create_table(
        "workspace_ai_credentials",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=True),
        sa.Column("key_last4", sa.String(length=8), nullable=True),
        sa.Column("selected_model", sa.String(length=160), nullable=True),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_status", sa.String(length=32), nullable=True),
        sa.Column("last_test_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "provider", name="uq_workspace_ai_provider"),
    )
    op.create_index(
        "ix_workspace_ai_credentials_workspace_id",
        "workspace_ai_credentials",
        ["workspace_id"],
    )
    op.create_index(
        "ix_workspace_ai_credentials_provider",
        "workspace_ai_credentials",
        ["provider"],
    )

    # 2. Extend reply_settings (existing workspaces remain on auto_reply safely)
    op.add_column("reply_settings", sa.Column("active_ai_provider", sa.String(length=32), nullable=True))
    op.add_column(
        "reply_settings",
        sa.Column(
            "comment_reply_mode",
            sa.String(length=24),
            nullable=False,
            server_default="auto_reply",
        ),
    )
    op.add_column(
        "reply_settings",
        sa.Column(
            "messenger_reply_mode",
            sa.String(length=24),
            nullable=False,
            server_default="auto_reply",
        ),
    )
    op.add_column("reply_settings", sa.Column("comment_ai_instruction", sa.Text(), nullable=True))
    op.add_column("reply_settings", sa.Column("messenger_ai_instruction", sa.Text(), nullable=True))

    # 3. Extend comments (preserve existing reply_mode untouched)
    op.add_column("comments", sa.Column("reply_mode_override", sa.String(length=24), nullable=True))
    op.add_column("comments", sa.Column("ai_provider", sa.String(length=32), nullable=True))
    op.add_column("comments", sa.Column("ai_model", sa.String(length=160), nullable=True))

    # 4. Extend messenger_conversations & messenger_messages
    op.add_column(
        "messenger_conversations",
        sa.Column("reply_mode_override", sa.String(length=24), nullable=True),
    )
    op.add_column("messenger_messages", sa.Column("ai_provider", sa.String(length=32), nullable=True))
    op.add_column("messenger_messages", sa.Column("ai_model", sa.String(length=160), nullable=True))

    # 5. Extend reply_logs
    op.add_column("reply_logs", sa.Column("reply_mode", sa.String(length=24), nullable=True))
    op.add_column("reply_logs", sa.Column("ai_provider", sa.String(length=32), nullable=True))
    op.add_column("reply_logs", sa.Column("ai_model", sa.String(length=160), nullable=True))


def downgrade() -> None:
    """Revert Phase 10 AI reply system schema changes."""
    op.drop_column("reply_logs", "ai_model")
    op.drop_column("reply_logs", "ai_provider")
    op.drop_column("reply_logs", "reply_mode")

    op.drop_column("messenger_messages", "ai_model")
    op.drop_column("messenger_messages", "ai_provider")
    op.drop_column("messenger_conversations", "reply_mode_override")

    op.drop_column("comments", "ai_model")
    op.drop_column("comments", "ai_provider")
    op.drop_column("comments", "reply_mode_override")

    op.drop_column("reply_settings", "messenger_ai_instruction")
    op.drop_column("reply_settings", "comment_ai_instruction")
    op.drop_column("reply_settings", "messenger_reply_mode")
    op.drop_column("reply_settings", "comment_reply_mode")
    op.drop_column("reply_settings", "active_ai_provider")

    op.drop_index("ix_workspace_ai_credentials_provider", table_name="workspace_ai_credentials")
    op.drop_index("ix_workspace_ai_credentials_workspace_id", table_name="workspace_ai_credentials")
    op.drop_table("workspace_ai_credentials")

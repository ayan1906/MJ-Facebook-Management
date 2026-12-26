"""phase 11 customer contacts lead capture

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-26 13:33:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create additive customer_contacts table for auto-captured leads."""
    op.create_table(
        "customer_contacts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("facebook_page_id", sa.UUID(), nullable=True),
        sa.Column("external_user_id", sa.String(length=128), nullable=True),
        sa.Column("customer_name", sa.String(length=150), nullable=False),
        sa.Column("phone", sa.String(length=40), nullable=True),
        sa.Column("email", sa.String(length=180), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("source_channel", sa.String(length=24), nullable=False, server_default="messenger"),
        sa.Column("source_ref_id", sa.String(length=128), nullable=True),
        sa.Column("lead_status", sa.String(length=24), nullable=False, server_default="new"),
        sa.Column("tags_json", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("last_contacted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["facebook_page_id"], ["facebook_pages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_customer_contacts_workspace_id", "customer_contacts", ["workspace_id"])
    op.create_index("ix_customer_contacts_facebook_page_id", "customer_contacts", ["facebook_page_id"])
    op.create_index("ix_customer_contacts_lead_status", "customer_contacts", ["lead_status"])
    op.create_index(
        "ix_customer_contacts_ws_page_ext",
        "customer_contacts",
        ["workspace_id", "facebook_page_id", "external_user_id"],
    )
    op.create_index("ix_customer_contacts_ws_phone", "customer_contacts", ["workspace_id", "phone"])
    op.create_index("ix_customer_contacts_ws_email", "customer_contacts", ["workspace_id", "email"])


def downgrade() -> None:
    """Drop customer_contacts table and indexes."""
    op.drop_index("ix_customer_contacts_ws_email", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_ws_phone", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_ws_page_ext", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_lead_status", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_facebook_page_id", table_name="customer_contacts")
    op.drop_index("ix_customer_contacts_workspace_id", table_name="customer_contacts")
    op.drop_table("customer_contacts")

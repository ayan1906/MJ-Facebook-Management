"""phase 14 invoice snapshots and renewal reminders

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-26 19:20:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Extend invoices with immutable snapshots and add renewal_reminders table."""
    jsonb_type = postgresql.JSONB(astext_type=sa.Text())

    op.add_column("invoices", sa.Column("workspace_name", sa.String(length=150), nullable=True))
    op.add_column("invoices", sa.Column("customer_name", sa.String(length=150), nullable=True))
    op.add_column("invoices", sa.Column("customer_email", sa.String(length=255), nullable=True))
    op.add_column("invoices", sa.Column("plan_name", sa.String(length=80), nullable=True))
    op.add_column("invoices", sa.Column("plan_slug", sa.String(length=64), nullable=True))
    op.add_column("invoices", sa.Column("payment_method", sa.String(length=32), nullable=True))
    op.add_column("invoices", sa.Column("transaction_id", sa.String(length=128), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("payment_status", sa.String(length=24), server_default="approved", nullable=True),
    )
    op.add_column(
        "invoices",
        sa.Column("billing_period_start", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "invoices",
        sa.Column("billing_period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("invoices", sa.Column("business_name", sa.String(length=120), nullable=True))
    op.add_column(
        "invoices",
        sa.Column("metadata", jsonb_type, server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.create_index("ix_invoices_transaction_id", "invoices", ["transaction_id"])
    op.create_index(
        "uq_invoices_one_per_payment",
        "invoices",
        ["payment_id"],
        unique=True,
        postgresql_where=sa.text("payment_id IS NOT NULL"),
    )

    op.create_table(
        "renewal_reminders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=False),
        sa.Column("stage", sa.String(length=24), nullable=False),
        sa.Column("channel", sa.String(length=24), nullable=False, server_default="in_app"),
        sa.Column("delivery_status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("scheduled_for", sa.Date(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "stage IN ('7d_before', '3d_before', '1d_before', 'on_expiry')",
            name="ck_renewal_reminders_stage",
        ),
        sa.CheckConstraint(
            "delivery_status IN ('queued', 'delivered', 'dismissed')",
            name="ck_renewal_reminders_delivery_status",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["workspace_subscriptions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("subscription_id", "stage", name="uq_renewal_reminders_sub_stage"),
    )
    op.create_index("ix_renewal_reminders_workspace_id", "renewal_reminders", ["workspace_id"])
    op.create_index("ix_renewal_reminders_subscription_id", "renewal_reminders", ["subscription_id"])
    op.create_index("ix_renewal_reminders_delivery_status", "renewal_reminders", ["delivery_status"])
    op.create_index("ix_renewal_reminders_scheduled_for", "renewal_reminders", ["scheduled_for"])
    op.create_index(
        "ix_renewal_reminders_ws_status",
        "renewal_reminders",
        ["workspace_id", "delivery_status"],
    )


def downgrade() -> None:
    """Revert renewal_reminders table and invoice snapshot columns."""
    op.drop_index("ix_renewal_reminders_ws_status", table_name="renewal_reminders")
    op.drop_index("ix_renewal_reminders_scheduled_for", table_name="renewal_reminders")
    op.drop_index("ix_renewal_reminders_delivery_status", table_name="renewal_reminders")
    op.drop_index("ix_renewal_reminders_subscription_id", table_name="renewal_reminders")
    op.drop_index("ix_renewal_reminders_workspace_id", table_name="renewal_reminders")
    op.drop_table("renewal_reminders")

    op.drop_index("uq_invoices_one_per_payment", table_name="invoices")
    op.drop_index("ix_invoices_transaction_id", table_name="invoices")
    op.drop_column("invoices", "metadata")
    op.drop_column("invoices", "business_name")
    op.drop_column("invoices", "billing_period_end")
    op.drop_column("invoices", "billing_period_start")
    op.drop_column("invoices", "payment_status")
    op.drop_column("invoices", "transaction_id")
    op.drop_column("invoices", "payment_method")
    op.drop_column("invoices", "plan_slug")
    op.drop_column("invoices", "plan_name")
    op.drop_column("invoices", "customer_email")
    op.drop_column("invoices", "customer_name")
    op.drop_column("invoices", "workspace_name")

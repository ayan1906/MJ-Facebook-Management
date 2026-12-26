"""phase 12 billing foundation

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-26 18:55:00.000000
"""

from datetime import datetime, timezone
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_SEED_PLANS = (
    {
        "id": "11111111-1111-4111-8111-000000000001",
        "slug": "free",
        "name": "Free",
        "description": "Starter monthly plan for testing MJ automation on a single Facebook Page.",
        "monthly_price": "0.00",
        "currency": "BDT",
        "is_active": True,
        "is_public": True,
        "sort_order": 1,
        "limits": {
            "pages": 1,
            "comments_per_day": 100,
            "messenger_per_day": 50,
            "team_members": 1,
            "scheduled_posts_per_month": 10,
            "automation_rules": 2,
            "reply_history_days": 7,
        },
        "features": {
            "comment_auto_reply": True,
            "messenger_auto_reply": True,
            "ai_reply_byok": True,
            "lead_capture": True,
            "priority_support": False,
            "unlimited_scheduled_posts": False,
        },
    },
    {
        "id": "11111111-1111-4111-8111-000000000002",
        "slug": "pro",
        "name": "Pro",
        "description": "For growing Facebook businesses managing multiple Pages and daily engagement.",
        "monthly_price": "799.00",
        "currency": "BDT",
        "is_active": True,
        "is_public": True,
        "sort_order": 2,
        "limits": {
            "pages": 5,
            "comments_per_day": 1000,
            "messenger_per_day": 500,
            "team_members": 3,
            "scheduled_posts_per_month": 100,
            "automation_rules": 10,
            "reply_history_days": 30,
        },
        "features": {
            "comment_auto_reply": True,
            "messenger_auto_reply": True,
            "ai_reply_byok": True,
            "lead_capture": True,
            "priority_support": False,
            "unlimited_scheduled_posts": False,
        },
    },
    {
        "id": "11111111-1111-4111-8111-000000000003",
        "slug": "ultra",
        "name": "Ultra",
        "description": "High-volume monthly automation for established stores and small teams.",
        "monthly_price": "1499.00",
        "currency": "BDT",
        "is_active": True,
        "is_public": True,
        "sort_order": 3,
        "limits": {
            "pages": 10,
            "comments_per_day": 3000,
            "messenger_per_day": 1500,
            "team_members": 5,
            "scheduled_posts_per_month": -1,
            "automation_rules": 30,
            "reply_history_days": 90,
        },
        "features": {
            "comment_auto_reply": True,
            "messenger_auto_reply": True,
            "ai_reply_byok": True,
            "lead_capture": True,
            "priority_support": True,
            "unlimited_scheduled_posts": True,
        },
    },
    {
        "id": "11111111-1111-4111-8111-000000000004",
        "slug": "business",
        "name": "Business",
        "description": "Full-scale monthly plan for agencies and multi-brand teams.",
        "monthly_price": "2999.00",
        "currency": "BDT",
        "is_active": True,
        "is_public": True,
        "sort_order": 4,
        "limits": {
            "pages": 25,
            "comments_per_day": 10000,
            "messenger_per_day": 5000,
            "team_members": 15,
            "scheduled_posts_per_month": -1,
            "automation_rules": 100,
            "reply_history_days": 365,
        },
        "features": {
            "comment_auto_reply": True,
            "messenger_auto_reply": True,
            "ai_reply_byok": True,
            "lead_capture": True,
            "priority_support": True,
            "unlimited_scheduled_posts": True,
        },
    },
)

_SEED_PAYMENT_METHODS = (
    {
        "id": "22222222-2222-4222-8222-000000000001",
        "method_code": "bkash",
        "display_name": "bKash",
        "sort_order": 1,
    },
    {
        "id": "22222222-2222-4222-8222-000000000002",
        "method_code": "nagad",
        "display_name": "Nagad",
        "sort_order": 2,
    },
    {
        "id": "22222222-2222-4222-8222-000000000003",
        "method_code": "ific_bank",
        "display_name": "IFIC Bank Transfer",
        "sort_order": 3,
    },
)


def upgrade() -> None:
    """Create additive billing foundation tables and idempotently seed defaults."""
    jsonb_type = postgresql.JSONB(astext_type=sa.Text())

    # 1. subscription_plans
    op.create_table(
        "subscription_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("monthly_price", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="BDT"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("limits", jsonb_type, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("features", jsonb_type, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("monthly_price >= 0", name="ck_subscription_plans_price_non_negative"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscription_plans_slug", "subscription_plans", ["slug"], unique=True)
    op.create_index("ix_subscription_plans_is_active", "subscription_plans", ["is_active"])
    op.create_index("ix_subscription_plans_is_public", "subscription_plans", ["is_public"])
    op.create_index("ix_subscription_plans_sort_order", "subscription_plans", ["sort_order"])

    # 2. workspace_subscriptions
    op.create_table(
        "workspace_subscriptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("billing_cycle", sa.String(length=16), nullable=False, server_default="monthly"),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'expired', 'cancelled')",
            name="ck_workspace_subscriptions_status",
        ),
        sa.CheckConstraint(
            "billing_cycle = 'monthly'",
            name="ck_workspace_subscriptions_monthly_only",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_workspace_subscriptions_workspace_id", "workspace_subscriptions", ["workspace_id"])
    op.create_index("ix_workspace_subscriptions_plan_id", "workspace_subscriptions", ["plan_id"])
    op.create_index("ix_workspace_subscriptions_status", "workspace_subscriptions", ["status"])
    op.create_index("ix_workspace_subscriptions_expires_at", "workspace_subscriptions", ["expires_at"])
    op.create_index(
        "ix_workspace_subscriptions_ws_created",
        "workspace_subscriptions",
        ["workspace_id", "created_at"],
    )
    op.create_index(
        "ix_workspace_subscriptions_status_expires",
        "workspace_subscriptions",
        ["status", "expires_at"],
    )
    op.create_index(
        "uq_workspace_subscriptions_one_active",
        "workspace_subscriptions",
        ["workspace_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    # 3. billing_payment_methods
    op.create_table(
        "billing_payment_methods",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("method_code", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("account_identifier", sa.String(length=160), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "method_code IN ('bkash', 'nagad', 'ific_bank')",
            name="ck_billing_payment_methods_code",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_payment_methods_method_code", "billing_payment_methods", ["method_code"], unique=True)
    op.create_index("ix_billing_payment_methods_is_enabled", "billing_payment_methods", ["is_enabled"])

    # 4. billing_payments
    op.create_table(
        "billing_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("payment_method", sa.String(length=32), nullable=False),
        sa.Column("transaction_id", sa.String(length=128), nullable=False),
        sa.Column("sender_reference", sa.String(length=128), nullable=True),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="BDT"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("admin_note", sa.Text(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("payment_proof_storage_key", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "payment_method IN ('bkash', 'nagad', 'ific_bank')",
            name="ck_billing_payments_method",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_billing_payments_status",
        ),
        sa.CheckConstraint("amount >= 0", name="ck_billing_payments_amount_non_negative"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["workspace_subscriptions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["plan_id"], ["subscription_plans.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_payments_workspace_id", "billing_payments", ["workspace_id"])
    op.create_index("ix_billing_payments_subscription_id", "billing_payments", ["subscription_id"])
    op.create_index("ix_billing_payments_plan_id", "billing_payments", ["plan_id"])
    op.create_index("ix_billing_payments_payment_method", "billing_payments", ["payment_method"])
    op.create_index("ix_billing_payments_transaction_id", "billing_payments", ["transaction_id"])
    op.create_index("ix_billing_payments_status", "billing_payments", ["status"])
    op.create_index("ix_billing_payments_ws_created", "billing_payments", ["workspace_id", "created_at"])
    op.create_index(
        "uq_billing_payments_method_txn_active",
        "billing_payments",
        ["payment_method", "transaction_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'approved')"),
    )

    # 5. usage_records
    op.create_table(
        "usage_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("metric", sa.String(length=40), nullable=False),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "metric IN ('comments', 'messenger', 'pages', 'team_members', 'automation_rules', 'scheduled_posts')",
            name="ck_usage_records_metric",
        ),
        sa.CheckConstraint("quantity >= 0", name="ck_usage_records_quantity_non_negative"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "metric", "usage_date", name="uq_usage_records_ws_metric_date"),
    )
    op.create_index("ix_usage_records_workspace_id", "usage_records", ["workspace_id"])
    op.create_index("ix_usage_records_metric", "usage_records", ["metric"])
    op.create_index("ix_usage_records_usage_date", "usage_records", ["usage_date"])
    op.create_index("ix_usage_records_ws_date", "usage_records", ["workspace_id", "usage_date"])

    # 6. subscription_events
    op.create_table(
        "subscription_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("metadata", jsonb_type, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["workspace_subscriptions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscription_events_workspace_id", "subscription_events", ["workspace_id"])
    op.create_index("ix_subscription_events_subscription_id", "subscription_events", ["subscription_id"])
    op.create_index("ix_subscription_events_event_type", "subscription_events", ["event_type"])
    op.create_index("ix_subscription_events_ws_created", "subscription_events", ["workspace_id", "created_at"])

    # 7. invoices
    op.create_table(
        "invoices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("payment_id", sa.Uuid(), nullable=True),
        sa.Column("invoice_number", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="BDT"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount >= 0", name="ck_invoices_amount_non_negative"),
        sa.CheckConstraint(
            "status IN ('draft', 'issued', 'paid', 'void')",
            name="ck_invoices_status",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subscription_id"], ["workspace_subscriptions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payment_id"], ["billing_payments.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invoices_workspace_id", "invoices", ["workspace_id"])
    op.create_index("ix_invoices_subscription_id", "invoices", ["subscription_id"])
    op.create_index("ix_invoices_payment_id", "invoices", ["payment_id"])
    op.create_index("ix_invoices_invoice_number", "invoices", ["invoice_number"], unique=True)
    op.create_index("ix_invoices_status", "invoices", ["status"])

    # Idempotent default plan & unconfigured payment method seeds (never overwrite existing rows)
    now_iso = datetime.now(timezone.utc).isoformat()
    for p in _SEED_PLANS:
        limits_json = json.dumps(p["limits"]).replace("'", "''")
        features_json = json.dumps(p["features"]).replace("'", "''")
        desc = p["description"].replace("'", "''")
        name = p["name"].replace("'", "''")
        op.execute(
            sa.text(
                f"INSERT INTO subscription_plans "
                f"(id, slug, name, description, monthly_price, currency, is_active, is_public, "
                f"sort_order, limits, features, created_at, updated_at) "
                f"VALUES ('{p['id']}', '{p['slug']}', '{name}', '{desc}', {p['monthly_price']}, "
                f"'{p['currency']}', true, true, {p['sort_order']}, "
                f"'{limits_json}'::jsonb, '{features_json}'::jsonb, '{now_iso}', '{now_iso}') "
                f"ON CONFLICT (slug) DO NOTHING"
            )
        )

    for m in _SEED_PAYMENT_METHODS:
        display_name = m["display_name"].replace("'", "''")
        op.execute(
            sa.text(
                f"INSERT INTO billing_payment_methods "
                f"(id, method_code, display_name, instructions, account_identifier, "
                f"is_enabled, sort_order, created_at, updated_at) "
                f"VALUES ('{m['id']}', '{m['method_code']}', '{display_name}', NULL, NULL, "
                f"false, {m['sort_order']}, '{now_iso}', '{now_iso}') "
                f"ON CONFLICT (method_code) DO NOTHING"
            )
        )


def downgrade() -> None:
    """Drop billing foundation tables in reverse dependency order."""
    op.drop_index("ix_invoices_status", table_name="invoices")
    op.drop_index("ix_invoices_invoice_number", table_name="invoices")
    op.drop_index("ix_invoices_payment_id", table_name="invoices")
    op.drop_index("ix_invoices_subscription_id", table_name="invoices")
    op.drop_index("ix_invoices_workspace_id", table_name="invoices")
    op.drop_table("invoices")

    op.drop_index("ix_subscription_events_ws_created", table_name="subscription_events")
    op.drop_index("ix_subscription_events_event_type", table_name="subscription_events")
    op.drop_index("ix_subscription_events_subscription_id", table_name="subscription_events")
    op.drop_index("ix_subscription_events_workspace_id", table_name="subscription_events")
    op.drop_table("subscription_events")

    op.drop_index("ix_usage_records_ws_date", table_name="usage_records")
    op.drop_index("ix_usage_records_usage_date", table_name="usage_records")
    op.drop_index("ix_usage_records_metric", table_name="usage_records")
    op.drop_index("ix_usage_records_workspace_id", table_name="usage_records")
    op.drop_table("usage_records")

    op.drop_index("uq_billing_payments_method_txn_active", table_name="billing_payments")
    op.drop_index("ix_billing_payments_ws_created", table_name="billing_payments")
    op.drop_index("ix_billing_payments_status", table_name="billing_payments")
    op.drop_index("ix_billing_payments_transaction_id", table_name="billing_payments")
    op.drop_index("ix_billing_payments_payment_method", table_name="billing_payments")
    op.drop_index("ix_billing_payments_plan_id", table_name="billing_payments")
    op.drop_index("ix_billing_payments_subscription_id", table_name="billing_payments")
    op.drop_index("ix_billing_payments_workspace_id", table_name="billing_payments")
    op.drop_table("billing_payments")

    op.drop_index("ix_billing_payment_methods_is_enabled", table_name="billing_payment_methods")
    op.drop_index("ix_billing_payment_methods_method_code", table_name="billing_payment_methods")
    op.drop_table("billing_payment_methods")

    op.drop_index("uq_workspace_subscriptions_one_active", table_name="workspace_subscriptions")
    op.drop_index("ix_workspace_subscriptions_status_expires", table_name="workspace_subscriptions")
    op.drop_index("ix_workspace_subscriptions_ws_created", table_name="workspace_subscriptions")
    op.drop_index("ix_workspace_subscriptions_expires_at", table_name="workspace_subscriptions")
    op.drop_index("ix_workspace_subscriptions_status", table_name="workspace_subscriptions")
    op.drop_index("ix_workspace_subscriptions_plan_id", table_name="workspace_subscriptions")
    op.drop_index("ix_workspace_subscriptions_workspace_id", table_name="workspace_subscriptions")
    op.drop_table("workspace_subscriptions")

    op.drop_index("ix_subscription_plans_sort_order", table_name="subscription_plans")
    op.drop_index("ix_subscription_plans_is_public", table_name="subscription_plans")
    op.drop_index("ix_subscription_plans_is_active", table_name="subscription_plans")
    op.drop_index("ix_subscription_plans_slug", table_name="subscription_plans")
    op.drop_table("subscription_plans")

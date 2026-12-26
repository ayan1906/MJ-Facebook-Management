from datetime import date, datetime
from decimal import Decimal
import re
from typing import TYPE_CHECKING, Any, Optional
import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.workspace import Workspace

# Real JSONB on PostgreSQL (Supabase); portable JSON on SQLite for unit tests.
JSONBType = JSONB().with_variant(JSON(), "sqlite")

SUBSCRIPTION_STATUSES = ("pending", "active", "expired", "cancelled")
PAYMENT_METHODS = ("bkash", "nagad", "ific_bank")
PAYMENT_STATUSES = ("pending", "approved", "rejected")
USAGE_METRICS = (
    "comments",
    "messenger",
    "pages",
    "team_members",
    "automation_rules",
    "scheduled_posts",
)
INVOICE_STATUSES = ("draft", "issued", "paid", "void")


def normalize_transaction_id(raw: Optional[str]) -> Optional[str]:
    """Normalize a manual payment transaction ID for duplicate protection.

    Trims whitespace, strips control characters, collapses internal whitespace,
    and uppercases for case-insensitive uniqueness comparisons.
    """
    if raw is None:
        return None
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "", str(raw))
    cleaned = re.sub(r"\s+", " ", cleaned).strip().upper()
    return cleaned or None


class SubscriptionPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Database-backed monthly subscription plan catalog (BDT)."""

    __tablename__ = "subscription_plans"
    __table_args__ = (
        CheckConstraint("monthly_price >= 0", name="ck_subscription_plans_price_non_negative"),
    )

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    monthly_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        default=Decimal("0.00"),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(8), default="BDT", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=True, index=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, index=True, nullable=False)
    limits: Mapped[dict[str, Any]] = mapped_column(JSONBType, default=dict, nullable=False)
    features: Mapped[dict[str, Any]] = mapped_column(JSONBType, default=dict, nullable=False)

    workspace_subscriptions: Mapped[list["WorkspaceSubscription"]] = relationship(
        back_populates="plan"
    )
    payments: Mapped[list["BillingPayment"]] = relationship(back_populates="plan")


class WorkspaceSubscription(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Workspace subscription record with full history support.

    A partial unique index guarantees at most one 'active' subscription per workspace.
    """

    __tablename__ = "workspace_subscriptions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'active', 'expired', 'cancelled')",
            name="ck_workspace_subscriptions_status",
        ),
        CheckConstraint(
            "billing_cycle = 'monthly'",
            name="ck_workspace_subscriptions_monthly_only",
        ),
        Index(
            "uq_workspace_subscriptions_one_active",
            "workspace_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
        Index(
            "ix_workspace_subscriptions_ws_created",
            "workspace_id",
            "created_at",
        ),
        Index(
            "ix_workspace_subscriptions_status_expires",
            "status",
            "expires_at",
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True, nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(16), default="monthly", nullable=False)
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=True,
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="workspace_subscriptions")
    plan: Mapped["SubscriptionPlan"] = relationship(back_populates="workspace_subscriptions")
    payments: Mapped[list["BillingPayment"]] = relationship(back_populates="subscription")
    events: Mapped[list["SubscriptionEvent"]] = relationship(back_populates="subscription")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="subscription")


class BillingPaymentMethod(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Admin-managed manual payment method configuration (no secrets or fake accounts)."""

    __tablename__ = "billing_payment_methods"
    __table_args__ = (
        CheckConstraint(
            "method_code IN ('bkash', 'nagad', 'ific_bank')",
            name="ck_billing_payment_methods_code",
        ),
    )

    method_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    account_identifier: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class BillingPayment(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Manual payment verification record (bKash, Nagad, IFIC Bank Transfer).

    Never stores PINs, OTPs, passwords, or card credentials.
    Duplicate active/approved transaction IDs per method are blocked at DB level.
    """

    __tablename__ = "billing_payments"
    __table_args__ = (
        CheckConstraint(
            "payment_method IN ('bkash', 'nagad', 'ific_bank')",
            name="ck_billing_payments_method",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_billing_payments_status",
        ),
        CheckConstraint("amount >= 0", name="ck_billing_payments_amount_non_negative"),
        Index(
            "uq_billing_payments_method_txn_active",
            "payment_method",
            "transaction_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'approved')"),
            sqlite_where=text("status IN ('pending', 'approved')"),
        ),
        Index("ix_billing_payments_ws_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    subscription_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("workspace_subscriptions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("subscription_plans.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    payment_method: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    transaction_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    sender_reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="BDT", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    admin_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    payment_proof_storage_key: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="billing_payments")
    subscription: Mapped[Optional["WorkspaceSubscription"]] = relationship(back_populates="payments")
    plan: Mapped["SubscriptionPlan"] = relationship(back_populates="payments")
    reviewer: Mapped[Optional["User"]] = relationship(foreign_keys=[reviewed_by])
    invoice: Mapped[Optional["Invoice"]] = relationship(back_populates="payment", uselist=False)


class UsageRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-workspace daily usage aggregation for plan quota enforcement."""

    __tablename__ = "usage_records"
    __table_args__ = (
        CheckConstraint(
            "metric IN ('comments', 'messenger', 'pages', 'team_members', 'automation_rules', 'scheduled_posts')",
            name="ck_usage_records_metric",
        ),
        CheckConstraint("quantity >= 0", name="ck_usage_records_quantity_non_negative"),
        UniqueConstraint("workspace_id", "metric", "usage_date", name="uq_usage_records_ws_metric_date"),
        Index("ix_usage_records_ws_date", "workspace_id", "usage_date"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    metric: Mapped[str] = mapped_column(String(40), index=True, nullable=False)
    usage_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    workspace: Mapped["Workspace"] = relationship(back_populates="usage_records")


class SubscriptionEvent(UUIDPrimaryKeyMixin, Base):
    """Immutable lifecycle audit log for workspace subscription events.

    Note: Python attribute is `event_metadata` mapped to DB column `metadata`
    because `metadata` is reserved by SQLAlchemy Declarative Base.
    """

    __tablename__ = "subscription_events"
    __table_args__ = (
        Index("ix_subscription_events_ws_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    subscription_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("workspace_subscriptions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    previous_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    new_status: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    actor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONBType,
        default=dict,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    workspace: Mapped["Workspace"] = relationship(back_populates="subscription_events")
    subscription: Mapped[Optional["WorkspaceSubscription"]] = relationship(back_populates="events")
    actor: Mapped[Optional["User"]] = relationship(foreign_keys=[actor_id])


class Invoice(Base):
    """Immutable billing invoice snapshot generated strictly from approved payments."""

    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_invoices_amount_non_negative"),
        CheckConstraint(
            "status IN ('draft', 'issued', 'paid', 'void')",
            name="ck_invoices_status",
        ),
        Index(
            "uq_invoices_one_per_payment",
            "payment_id",
            unique=True,
            postgresql_where=text("payment_id IS NOT NULL"),
            sqlite_where=text("payment_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    subscription_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("workspace_subscriptions.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    payment_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("billing_payments.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    invoice_number: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="BDT", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", index=True, nullable=False)
    issued_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Immutable snapshot fields (preserved even if plan/workspace details change later)
    workspace_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    customer_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    plan_name: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    plan_slug: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payment_method: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    transaction_id: Mapped[Optional[str]] = mapped_column(String(128), index=True, nullable=True)
    payment_status: Mapped[Optional[str]] = mapped_column(
        String(24),
        default="approved",
        server_default="approved",
        nullable=True,
    )
    billing_period_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    billing_period_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    business_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    invoice_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONBType,
        default=dict,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    workspace: Mapped["Workspace"] = relationship(back_populates="invoices")
    subscription: Mapped[Optional["WorkspaceSubscription"]] = relationship(back_populates="invoices")
    payment: Mapped[Optional["BillingPayment"]] = relationship(back_populates="invoice")


REMINDER_STAGES = ("7d_before", "3d_before", "1d_before", "on_expiry")
REMINDER_DELIVERY_STATUSES = ("queued", "delivered", "dismissed")


class RenewalReminder(Base):
    """Idempotent in-app renewal reminder record (clearly distinguishes queued vs delivered)."""

    __tablename__ = "renewal_reminders"
    __table_args__ = (
        CheckConstraint(
            "stage IN ('7d_before', '3d_before', '1d_before', 'on_expiry')",
            name="ck_renewal_reminders_stage",
        ),
        CheckConstraint(
            "delivery_status IN ('queued', 'delivered', 'dismissed')",
            name="ck_renewal_reminders_delivery_status",
        ),
        UniqueConstraint(
            "subscription_id",
            "stage",
            name="uq_renewal_reminders_sub_stage",
        ),
        Index("ix_renewal_reminders_ws_status", "workspace_id", "delivery_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspace_subscriptions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    stage: Mapped[str] = mapped_column(String(24), nullable=False)
    channel: Mapped[str] = mapped_column(String(24), default="in_app", nullable=False)
    delivery_status: Mapped[str] = mapped_column(
        String(24),
        default="queued",
        index=True,
        nullable=False,
    )
    scheduled_for: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

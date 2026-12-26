import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import math
from typing import Any, Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.billing import (
    BillingPayment,
    SubscriptionEvent,
    SubscriptionPlan,
    WorkspaceSubscription,
)


class BillingServiceError(Exception):
    """Base error for subscription domain rule violations."""

    def __init__(self, message: str, *, code: str = "billing_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class PlanNotFoundError(BillingServiceError):
    """Raised when a requested subscription plan does not exist or is unavailable."""

    def __init__(self, message: str = "Subscription plan not found or unavailable.") -> None:
        super().__init__(message, code="plan_not_found")


class PaymentVerificationRequiredError(BillingServiceError):
    """Raised when attempting to activate a paid plan without a verified payment."""

    def __init__(
        self,
        message: str = "Verified payment is required before activating a paid subscription.",
    ) -> None:
        super().__init__(message, code="payment_verification_required")


@dataclass(frozen=True)
class PlanChangeDecision:
    action: str  # "activate_free" | "already_active" | "downgrade_deferred" | "payment_required"
    payment_required: bool
    message: str
    target_plan: SubscriptionPlan
    current_subscription: Optional[WorkspaceSubscription]


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC (handles SQLite naive values)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def add_calendar_months(dt: datetime, months: int) -> datetime:
    """Advance a timestamp by N calendar months with safe month-end clamping."""
    if months < 1:
        raise ValueError("months must be >= 1")
    utc_dt = ensure_utc(dt)
    total_months = (utc_dt.month - 1) + months
    year = utc_dt.year + (total_months // 12)
    month = (total_months % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return utc_dt.replace(year=year, month=month, day=min(utc_dt.day, last_day))


def add_one_calendar_month(dt: datetime) -> datetime:
    """Advance a timestamp by exactly one calendar month.

    Clamps month-end days safely (e.g. Jan 31 -> Feb 28, or Feb 29 on leap years).
    """
    return add_calendar_months(dt, 1)


def calculate_monthly_period(
    starts_at: Optional[datetime] = None,
) -> tuple[datetime, datetime]:
    """Calculate timezone-aware monthly (starts_at, expires_at) timestamps."""
    start = ensure_utc(starts_at) if starts_at is not None else datetime.now(timezone.utc)
    end = add_one_calendar_month(start)
    return start, end


def is_subscription_expired(
    subscription: WorkspaceSubscription,
    now: Optional[datetime] = None,
) -> bool:
    """Return True if a subscription has passed its expiry timestamp."""
    if subscription.status == "expired":
        return True
    if subscription.status != "active" or subscription.expires_at is None:
        return False
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    return ensure_utc(subscription.expires_at) <= ref_now


def calculate_remaining_days(
    expires_at: Optional[datetime],
    now: Optional[datetime] = None,
) -> Optional[int]:
    """Return whole remaining days (ceiling) until expiry, or 0 if expired."""
    if expires_at is None:
        return None
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    delta_seconds = (ensure_utc(expires_at) - ref_now).total_seconds()
    if delta_seconds <= 0:
        return 0
    return int(math.ceil(delta_seconds / 86400.0))


def is_free_plan(plan: SubscriptionPlan) -> bool:
    """Return True when a plan has zero monthly price."""
    return Decimal(plan.monthly_price) == Decimal("0.00")


COMPLIMENTARY_EVENT_TYPE = "admin_complimentary_activation"
COMPLIMENTARY_REVOKED_EVENT_TYPE = "admin_complimentary_revoked"


def get_complimentary_subscription_ids(
    db: Session,
    subscription_ids: Optional[Iterable[uuid.UUID]] = None,
) -> set[uuid.UUID]:
    """Return subscription IDs granted as complimentary (and NOT backed by an approved payment).

    Single source of truth reused by customer billing, admin overview/MRR,
    renewal reminders, and complimentary management endpoints.
    """
    stmt = select(SubscriptionEvent.subscription_id).where(
        SubscriptionEvent.event_type == COMPLIMENTARY_EVENT_TYPE,
        SubscriptionEvent.subscription_id.is_not(None),
    )
    if subscription_ids is not None:
        id_list = [sid for sid in set(subscription_ids) if sid is not None]
        if not id_list:
            return set()
        stmt = stmt.where(SubscriptionEvent.subscription_id.in_(id_list))

    candidate_ids = {sid for sid in db.scalars(stmt).all() if sid is not None}
    if not candidate_ids:
        return set()

    # Safety guard: a subscription linked to an approved BillingPayment is always paid.
    paid_ids = {
        sid
        for sid in db.scalars(
            select(BillingPayment.subscription_id).where(
                BillingPayment.subscription_id.in_(candidate_ids),
                BillingPayment.status == "approved",
            )
        ).all()
        if sid is not None
    }
    return candidate_ids - paid_ids


def is_complimentary_subscription(
    db: Session,
    subscription: Optional[WorkspaceSubscription],
) -> bool:
    """Return True if the given subscription is a complimentary grant."""
    if subscription is None:
        return False
    return subscription.id in get_complimentary_subscription_ids(db, [subscription.id])


def get_revoked_complimentary_ids(
    db: Session,
    subscription_ids: Iterable[uuid.UUID],
) -> set[uuid.UUID]:
    """Return complimentary subscription IDs revoked via admin_complimentary_revoked."""
    id_list = [sid for sid in set(subscription_ids) if sid is not None]
    if not id_list:
        return set()
    rows = db.scalars(
        select(SubscriptionEvent.subscription_id).where(
            SubscriptionEvent.subscription_id.in_(id_list),
            SubscriptionEvent.event_type == COMPLIMENTARY_REVOKED_EVENT_TYPE,
        )
    ).all()
    return {sid for sid in rows if sid is not None}


def get_subscription_grant_type(
    subscription: Optional[WorkspaceSubscription],
    *,
    complimentary_ids: set[uuid.UUID],
) -> str:
    """Classify a subscription as 'none', 'complimentary', 'free', or 'paid'."""
    if subscription is None:
        return "none"
    if subscription.id in complimentary_ids:
        return "complimentary"
    if subscription.plan is not None and is_free_plan(subscription.plan):
        return "free"
    return "paid"


def record_subscription_event(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    event_type: str,
    subscription_id: Optional[uuid.UUID] = None,
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    actor_id: Optional[uuid.UUID] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> SubscriptionEvent:
    """Append an immutable subscription lifecycle audit event."""
    event = SubscriptionEvent(
        workspace_id=workspace_id,
        subscription_id=subscription_id,
        event_type=event_type,
        previous_status=previous_status,
        new_status=new_status,
        actor_id=actor_id,
        event_metadata=dict(metadata or {}),
    )
    db.add(event)
    return event


def get_public_plans(db: Session) -> list[SubscriptionPlan]:
    """Return active public subscription plans ordered for display."""
    return list(
        db.scalars(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.is_active.is_(True), SubscriptionPlan.is_public.is_(True))
            .order_by(SubscriptionPlan.sort_order.asc(), SubscriptionPlan.monthly_price.asc())
        ).all()
    )


def get_public_plan_by_id(db: Session, plan_id: uuid.UUID) -> Optional[SubscriptionPlan]:
    """Return a single active public plan by ID."""
    return db.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.id == plan_id,
            SubscriptionPlan.is_active.is_(True),
            SubscriptionPlan.is_public.is_(True),
        )
    )


def expire_due_subscriptions(
    db: Session,
    *,
    workspace_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
    actor_id: Optional[uuid.UUID] = None,
    commit: bool = True,
) -> list[uuid.UUID]:
    """Idempotently mark active subscriptions past expires_at as expired.

    Note: There is no built-in billing scheduler yet. This function is designed
    to be called safely from a future cron/worker task and on subscription reads.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    stmt = select(WorkspaceSubscription).where(
        WorkspaceSubscription.status == "active",
        WorkspaceSubscription.expires_at.is_not(None),
        WorkspaceSubscription.expires_at <= ref_now,
    )
    if workspace_id is not None:
        stmt = stmt.where(WorkspaceSubscription.workspace_id == workspace_id)

    due = list(db.scalars(stmt).all())
    if not due:
        return []

    expired_ids: list[uuid.UUID] = []
    for sub in due:
        if not is_subscription_expired(sub, now=ref_now):
            continue
        prev = sub.status
        sub.status = "expired"
        expired_ids.append(sub.id)
        record_subscription_event(
            db,
            workspace_id=sub.workspace_id,
            subscription_id=sub.id,
            event_type="subscription_expired",
            previous_status=prev,
            new_status="expired",
            actor_id=actor_id,
            metadata={
                "plan_id": str(sub.plan_id),
                "expires_at": ensure_utc(sub.expires_at).isoformat() if sub.expires_at else None,
            },
        )

    if commit and expired_ids:
        db.commit()
    elif expired_ids:
        db.flush()

    return expired_ids


def get_active_subscription(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    expire_if_due: bool = True,
    now: Optional[datetime] = None,
) -> Optional[WorkspaceSubscription]:
    """Return the workspace's current active subscription (if any)."""
    if expire_if_due:
        expire_due_subscriptions(db, workspace_id=workspace_id, now=now, commit=True)

    return db.scalar(
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.plan))
        .where(
            WorkspaceSubscription.workspace_id == workspace_id,
            WorkspaceSubscription.status == "active",
        )
    )


def get_current_subscription(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    expire_if_due: bool = True,
    now: Optional[datetime] = None,
) -> Optional[WorkspaceSubscription]:
    """Return active subscription, or latest historical subscription if none is active."""
    active = get_active_subscription(db, workspace_id, expire_if_due=expire_if_due, now=now)
    if active is not None:
        return active

    return db.scalar(
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.plan))
        .where(WorkspaceSubscription.workspace_id == workspace_id)
        .order_by(WorkspaceSubscription.created_at.desc())
        .limit(1)
    )


def get_subscription_history(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[WorkspaceSubscription], int]:
    """Return paginated subscription history strictly for one workspace."""
    base_stmt = select(WorkspaceSubscription).where(
        WorkspaceSubscription.workspace_id == workspace_id
    )
    total = db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0
    rows = list(
        db.scalars(
            base_stmt.options(joinedload(WorkspaceSubscription.plan))
            .order_by(WorkspaceSubscription.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return rows, int(total)


def assign_free_subscription(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    free_plan: Optional[SubscriptionPlan] = None,
    actor_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
) -> tuple[WorkspaceSubscription, bool]:
    """Activate the Free monthly plan if the workspace has no active subscription.

    Returns (subscription, created_new). Safe under concurrent calls via the
    partial unique index `uq_workspace_subscriptions_one_active`.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    expire_due_subscriptions(db, workspace_id=workspace_id, now=ref_now, actor_id=actor_id, commit=True)

    existing_active = get_active_subscription(db, workspace_id, expire_if_due=False, now=ref_now)
    if existing_active is not None:
        return existing_active, False

    plan = free_plan or db.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.slug == "free",
            SubscriptionPlan.is_active.is_(True),
        )
    )
    if plan is None or not is_free_plan(plan):
        raise PlanNotFoundError("Free subscription plan is not available.")

    starts_at, expires_at = calculate_monthly_period(ref_now)
    sub = WorkspaceSubscription(
        workspace_id=workspace_id,
        plan_id=plan.id,
        status="active",
        billing_cycle="monthly",
        starts_at=starts_at,
        expires_at=expires_at,
    )

    try:
        db.add(sub)
        db.flush()
        record_subscription_event(
            db,
            workspace_id=workspace_id,
            subscription_id=sub.id,
            event_type="free_plan_activated",
            previous_status=None,
            new_status="active",
            actor_id=actor_id,
            metadata={
                "plan_id": str(plan.id),
                "plan_slug": plan.slug,
                "billing_cycle": "monthly",
                "starts_at": starts_at.isoformat(),
                "expires_at": expires_at.isoformat(),
            },
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        concurrent_active = get_active_subscription(
            db, workspace_id, expire_if_due=False, now=ref_now
        )
        if concurrent_active is not None:
            return concurrent_active, False
        raise

    loaded = db.scalar(
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.plan))
        .where(WorkspaceSubscription.id == sub.id)
    )
    return loaded or sub, True


def validate_plan_change(
    db: Session,
    workspace_id: uuid.UUID,
    target_plan: SubscriptionPlan,
    *,
    now: Optional[datetime] = None,
) -> PlanChangeDecision:
    """Evaluate a requested plan change without mutating subscription state."""
    current = get_active_subscription(db, workspace_id, expire_if_due=True, now=now)

    if current is not None and current.plan_id == target_plan.id:
        return PlanChangeDecision(
            action="already_active",
            payment_required=False,
            message=f"{target_plan.name} is already your active plan.",
            target_plan=target_plan,
            current_subscription=current,
        )

    if is_free_plan(target_plan):
        if current is None:
            return PlanChangeDecision(
                action="activate_free",
                payment_required=False,
                message="Eligible for immediate Free plan activation.",
                target_plan=target_plan,
                current_subscription=None,
            )
        # Active paid subscription -> never silently downgrade limits mid-cycle
        return PlanChangeDecision(
            action="downgrade_deferred",
            payment_required=False,
            message=(
                "Your current paid subscription remains active until the end of its "
                "billing cycle. Downgrade to Free will be handled at cycle end."
            ),
            target_plan=target_plan,
            current_subscription=current,
        )

    # Paid plans always require verified manual payment before activation
    return PlanChangeDecision(
        action="payment_required",
        payment_required=True,
        message=(
            "Payment verification is required before activating a paid plan. "
            "Your current subscription remains unchanged."
        ),
        target_plan=target_plan,
        current_subscription=current,
    )


def select_subscription_plan(
    db: Session,
    workspace_id: uuid.UUID,
    plan_id: uuid.UUID,
    *,
    actor_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
) -> tuple[PlanChangeDecision, Optional[WorkspaceSubscription]]:
    """Handle customer plan selection safely.

    - Free plan: activates immediately if no active subscription exists.
    - Active paid -> Free downgrade: deferred (current paid limits preserved).
    - Paid plan: NEVER activates and NEVER creates fake payments; returns payment_required.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    target_plan = get_public_plan_by_id(db, plan_id)
    if target_plan is None:
        raise PlanNotFoundError()

    decision = validate_plan_change(db, workspace_id, target_plan, now=ref_now)

    if decision.action == "activate_free":
        sub, created = assign_free_subscription(
            db,
            workspace_id,
            free_plan=target_plan,
            actor_id=actor_id,
            now=ref_now,
        )
        if not created:
            # Concurrent request activated a subscription between validate and insert
            refreshed = validate_plan_change(db, workspace_id, target_plan, now=ref_now)
            return refreshed, refreshed.current_subscription
        return decision, sub

    if decision.action == "downgrade_deferred":
        record_subscription_event(
            db,
            workspace_id=workspace_id,
            subscription_id=decision.current_subscription.id if decision.current_subscription else None,
            event_type="downgrade_requested",
            previous_status=decision.current_subscription.status if decision.current_subscription else None,
            new_status=decision.current_subscription.status if decision.current_subscription else None,
            actor_id=actor_id,
            metadata={
                "current_plan_id": str(decision.current_subscription.plan_id)
                if decision.current_subscription
                else None,
                "requested_plan_id": str(target_plan.id),
                "requested_plan_slug": target_plan.slug,
                "deferred_until": (
                    ensure_utc(decision.current_subscription.expires_at).isoformat()
                    if decision.current_subscription and decision.current_subscription.expires_at
                    else None
                ),
            },
        )
        db.commit()
        return decision, decision.current_subscription

    if decision.action == "payment_required":
        record_subscription_event(
            db,
            workspace_id=workspace_id,
            subscription_id=decision.current_subscription.id if decision.current_subscription else None,
            event_type="paid_plan_payment_required",
            previous_status=decision.current_subscription.status if decision.current_subscription else None,
            new_status=decision.current_subscription.status if decision.current_subscription else None,
            actor_id=actor_id,
            metadata={
                "requested_plan_id": str(target_plan.id),
                "requested_plan_slug": target_plan.slug,
                "amount": str(target_plan.monthly_price),
                "currency": target_plan.currency,
            },
        )
        db.commit()
        return decision, decision.current_subscription

    # already_active
    return decision, decision.current_subscription


def activate_paid_subscription_with_verified_payment(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    plan: SubscriptionPlan,
    payment: Optional[BillingPayment],
    actor_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
    commit: bool = True,
    allow_replace_paid: bool = True,
) -> WorkspaceSubscription:
    """Internal domain guard: activate a paid subscription ONLY with an approved payment.

    Not exposed via any customer API endpoint. Reserved for Step 4 Admin approval.
    """
    if not is_free_plan(plan):
        if payment is None or payment.status != "approved":
            raise PaymentVerificationRequiredError()
        if payment.workspace_id != workspace_id or payment.plan_id != plan.id:
            raise PaymentVerificationRequiredError(
                "Payment does not match the requested workspace or plan."
            )
        if Decimal(payment.amount) < Decimal(plan.monthly_price):
            raise PaymentVerificationRequiredError(
                "Approved payment amount is lower than the plan's monthly price."
            )
        if payment.reviewed_at is None or payment.reviewed_by is None:
            raise PaymentVerificationRequiredError(
                "Approved payment must include reviewer verification metadata."
            )
        if payment.subscription_id is not None:
            raise BillingServiceError(
                "This approved payment has already been used to activate a subscription.",
                code="payment_already_used",
            )

    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    existing_active = get_active_subscription(db, workspace_id, expire_if_due=False, now=ref_now)
    previous_status = None
    if existing_active is not None:
        if (
            not allow_replace_paid
            and existing_active.plan is not None
            and not is_free_plan(existing_active.plan)
        ):
            raise BillingServiceError(
                "Workspace already has an active paid subscription. Resolve it before approving a new paid plan.",
                code="active_paid_subscription_conflict",
            )
        previous_status = existing_active.status
        existing_active.status = "cancelled"
        existing_active.cancelled_at = ref_now
        db.flush()

    starts_at, expires_at = calculate_monthly_period(ref_now)
    sub = WorkspaceSubscription(
        workspace_id=workspace_id,
        plan_id=plan.id,
        status="active",
        billing_cycle="monthly",
        starts_at=starts_at,
        expires_at=expires_at,
    )
    db.add(sub)
    db.flush()

    if payment is not None:
        payment.subscription_id = sub.id

    record_subscription_event(
        db,
        workspace_id=workspace_id,
        subscription_id=sub.id,
        event_type="paid_plan_activated" if not is_free_plan(plan) else "free_plan_activated",
        previous_status=previous_status,
        new_status="active",
        actor_id=actor_id,
        metadata={
            "plan_id": str(plan.id),
            "plan_slug": plan.slug,
            "payment_id": str(payment.id) if payment else None,
            "starts_at": starts_at.isoformat(),
            "expires_at": expires_at.isoformat(),
        },
    )
    if commit:
        db.commit()
        db.refresh(sub)
    else:
        db.flush()
    return sub

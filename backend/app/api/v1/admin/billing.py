from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.billing import (
    BillingPayment,
    BillingPaymentMethod,
    Invoice,
    RenewalReminder,
    SubscriptionEvent,
    SubscriptionPlan,
    UsageRecord,
    WorkspaceSubscription,
)
from app.models.comment import Comment
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_log import ReplyLog
from app.models.team import WorkspaceMembership
from app.models.user import User
from app.models.workspace import Workspace
from app.services.audit_service import record_audit_log
from app.services.invoice_service import (
    InvoiceNotFoundError,
    get_admin_invoice_detail,
    list_admin_invoices,
)
from app.services.payment_service import (
    PaymentConflictError,
    PaymentNotFoundError,
    PaymentValidationError,
    approve_payment,
    get_admin_payment_detail,
    is_payment_method_usable,
    list_admin_payments,
    list_all_payment_methods,
    reject_payment,
    update_payment_method,
)
from app.services.subscription_service import (
    COMPLIMENTARY_EVENT_TYPE,
    COMPLIMENTARY_REVOKED_EVENT_TYPE,
    add_calendar_months,
    add_one_calendar_month,
    calculate_monthly_period,
    calculate_remaining_days,
    ensure_utc,
    expire_due_subscriptions,
    get_active_subscription,
    get_complimentary_subscription_ids,
    get_revoked_complimentary_ids,
    get_subscription_grant_type,
    is_complimentary_subscription,
    is_free_plan,
    record_subscription_event,
)
from app.services.usage_service import (
    DHAKA_TZ,
    METRIC_CONFIG,
    current_business_date,
    get_plan_limit,
)

router = APIRouter(prefix="/billing", tags=["admin-billing"])


class AdminApprovePaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admin_note: str = Field(min_length=1, max_length=1000)


class AdminRejectPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rejection_reason: str = Field(min_length=1, max_length=1000)
    admin_note: Optional[str] = Field(default=None, max_length=1000)


class AdminPaymentMethodUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    account_identifier: Optional[str] = Field(default=None, max_length=160)
    instructions: Optional[str] = Field(default=None, max_length=2000)
    is_enabled: Optional[bool] = None
    sort_order: Optional[int] = Field(default=None, ge=0, le=100)


def _format_money(value: Decimal | int | float) -> int | float:
    dec = Decimal(value)
    if dec == dec.to_integral_value():
        return int(dec)
    return float(dec)


def _serialize_admin_payment(
    payment: BillingPayment,
    customer: Optional[User] = None,
    *,
    include_detail: bool = False,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(payment.id),
        "workspace_id": str(payment.workspace_id),
        "workspace_name": payment.workspace.name if payment.workspace is not None else None,
        "customer": (
            {
                "id": str(customer.id),
                "email": customer.email,
                "full_name": customer.full_name,
            }
            if customer is not None
            else None
        ),
        "plan_id": str(payment.plan_id),
        "plan": (
            {
                "id": str(payment.plan.id),
                "slug": payment.plan.slug,
                "name": payment.plan.name,
                "monthly_price": _format_money(payment.plan.monthly_price),
                "currency": payment.plan.currency,
            }
            if payment.plan is not None
            else None
        ),
        "subscription_id": str(payment.subscription_id) if payment.subscription_id else None,
        "payment_method": payment.payment_method,
        "transaction_id": payment.transaction_id,
        "sender_reference": payment.sender_reference,
        "amount": _format_money(payment.amount),
        "currency": payment.currency,
        "status": payment.status,
        "has_proof": bool(payment.payment_proof_storage_key),
        "submitted_at": ensure_utc(payment.submitted_at).isoformat(),
        "reviewed_at": ensure_utc(payment.reviewed_at).isoformat() if payment.reviewed_at else None,
        "reviewed_by": str(payment.reviewed_by) if payment.reviewed_by else None,
        "reviewer_email": payment.reviewer.email if payment.reviewer is not None else None,
    }
    if include_detail:
        data["admin_note"] = payment.admin_note
        data["rejection_reason"] = payment.rejection_reason
        data["payment_proof_storage_key"] = payment.payment_proof_storage_key
    return data


def _serialize_admin_subscription(sub: WorkspaceSubscription) -> dict[str, Any]:
    return {
        "id": str(sub.id),
        "workspace_id": str(sub.workspace_id),
        "plan_id": str(sub.plan_id),
        "plan_slug": sub.plan.slug if sub.plan is not None else None,
        "plan_name": sub.plan.name if sub.plan is not None else None,
        "status": sub.status,
        "billing_cycle": sub.billing_cycle,
        "starts_at": ensure_utc(sub.starts_at).isoformat() if sub.starts_at else None,
        "expires_at": ensure_utc(sub.expires_at).isoformat() if sub.expires_at else None,
    }


def _serialize_admin_payment_method(method: BillingPaymentMethod) -> dict[str, Any]:
    return {
        "id": str(method.id),
        "method_code": method.method_code,
        "display_name": method.display_name,
        "account_identifier": method.account_identifier,
        "instructions": method.instructions,
        "is_enabled": method.is_enabled,
        "is_configured": is_payment_method_usable(method),
        "sort_order": method.sort_order,
        "updated_at": ensure_utc(method.updated_at).isoformat(),
    }


@router.get("/payments")
def list_payment_queue(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    payment_method: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List manual billing payments for Main Admin review."""
    _ = admin_user
    try:
        rows, total = list_admin_payments(
            db,
            status_filter=status_filter,
            payment_method=payment_method,
            search_txn=search,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
    except PaymentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc

    return {
        "items": [
            _serialize_admin_payment(row["payment"], row["customer"], include_detail=False)
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/payments/{payment_id}")
def get_payment_detail(
    payment_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return detailed manual payment info for Main Admin review."""
    _ = admin_user
    try:
        row = get_admin_payment_detail(db, payment_id)
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    return _serialize_admin_payment(row["payment"], row["customer"], include_detail=True)


@router.post("/payments/{payment_id}/approve")
def approve_billing_payment(
    payment_id: uuid.UUID,
    payload: AdminApprovePaymentRequest,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify and approve a pending payment and activate the paid monthly subscription."""
    try:
        payment, subscription = approve_payment(
            db,
            payment_id=payment_id,
            admin_user_id=admin_user.id,
            admin_note=payload.admin_note,
        )
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PaymentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
    except PaymentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc

    return {
        "status": "approved",
        "message": "Payment approved and monthly subscription activated.",
        "payment": _serialize_admin_payment(payment, include_detail=True),
        "subscription": _serialize_admin_subscription(subscription),
    }


@router.post("/payments/{payment_id}/reject")
def reject_billing_payment(
    payment_id: uuid.UUID,
    payload: AdminRejectPaymentRequest,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Reject a pending payment with a required customer-visible reason."""
    try:
        payment = reject_payment(
            db,
            payment_id=payment_id,
            admin_user_id=admin_user.id,
            rejection_reason=payload.rejection_reason,
            admin_note=payload.admin_note,
        )
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PaymentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
    except PaymentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc

    return {
        "status": "rejected",
        "message": "Payment rejected. Current workspace subscription remains unchanged.",
        "payment": _serialize_admin_payment(payment, include_detail=True),
    }


@router.get("/payment-methods")
def get_admin_payment_methods(
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List all manual payment method configurations (enabled and disabled)."""
    _ = admin_user
    methods = list_all_payment_methods(db)
    return {"items": [_serialize_admin_payment_method(m) for m in methods]}


@router.patch("/payment-methods/{method_code}")
def patch_admin_payment_method(
    method_code: str,
    payload: AdminPaymentMethodUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Configure or enable/disable a manual payment method (Main Admin only)."""
    try:
        method = update_payment_method(
            db,
            method_code=method_code,
            admin_user_id=admin_user.id,
            display_name=payload.display_name,
            account_identifier=payload.account_identifier,
            instructions=payload.instructions,
            is_enabled=payload.is_enabled,
            sort_order=payload.sort_order,
            provided_fields=set(payload.model_fields_set),
        )
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PaymentValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc

    return _serialize_admin_payment_method(method)


# =====================================================================
# MAIN ADMIN BUSINESS OVERVIEW, PLANS, CUSTOMERS & SUBSCRIPTION MGMT
# =====================================================================


SUPPORTED_MANAGE_ACTIONS = (
    "assign_plan",
    "upgrade",
    "downgrade",
    "activate_complimentary",
    "revoke_complimentary",
    "extend",
    "custom_expiry",
    "suspend",
    "reactivate",
    "cancel",
)


class AdminManageSubscriptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    action: str = Field(min_length=1, max_length=32)
    plan_id: Optional[uuid.UUID] = None
    duration_months: Optional[int] = Field(default=None, ge=1, le=36)
    starts_at: Optional[datetime] = None
    custom_expires_at: Optional[datetime] = None
    no_expiry: bool = False
    effective_mode: str = Field(default="immediate", max_length=24)  # immediate | next_cycle
    reason: str = Field(min_length=3, max_length=1000)
    internal_note: Optional[str] = Field(default=None, max_length=1000)


def _get_suspended_subscription_ids(
    db: Session,
    *,
    now: Optional[datetime] = None,
) -> set[uuid.UUID]:
    """Return WorkspaceSubscription IDs whose latest lifecycle event is admin_subscription_suspended."""
    _ = now
    cancelled_subs = list(
        db.scalars(
            select(WorkspaceSubscription.id).where(WorkspaceSubscription.status == "cancelled")
        ).all()
    )
    if not cancelled_subs:
        return set()
    events = list(
        db.scalars(
            select(SubscriptionEvent)
            .where(
                SubscriptionEvent.subscription_id.in_(cancelled_subs),
                SubscriptionEvent.event_type.in_(
                    (
                        "admin_subscription_suspended",
                        "admin_subscription_cancelled",
                        "admin_subscription_reactivated",
                    )
                ),
            )
            .order_by(SubscriptionEvent.created_at.asc())
        ).all()
    )
    latest_by_sub: dict[uuid.UUID, str] = {}
    for ev in events:
        if ev.subscription_id is not None:
            latest_by_sub[ev.subscription_id] = ev.event_type
    return {
        sub_id
        for sub_id, ev_type in latest_by_sub.items()
        if ev_type == "admin_subscription_suspended"
    }


def _build_workspace_usage_snapshots(
    db: Session,
    ws_ids: set[uuid.UUID],
    subs_by_ws: dict[uuid.UUID, WorkspaceSubscription],
    *,
    now: Optional[datetime] = None,
) -> dict[uuid.UUID, dict[str, int]]:
    """Return batched live usage counts for a set of workspaces (zero N+1)."""
    if not ws_ids:
        return {}

    today = current_business_date(now)

    # Daily comments & messenger
    daily_rows = db.execute(
        select(
            UsageRecord.workspace_id,
            UsageRecord.metric,
            func.coalesce(func.sum(UsageRecord.quantity), 0),
        )
        .where(
            UsageRecord.workspace_id.in_(ws_ids),
            UsageRecord.metric.in_(("comments", "messenger")),
            UsageRecord.usage_date == today,
        )
        .group_by(UsageRecord.workspace_id, UsageRecord.metric)
    ).all()
    comments_by_ws: dict[uuid.UUID, int] = {}
    messenger_by_ws: dict[uuid.UUID, int] = {}
    for ws_id, metric, qty in daily_rows:
        if metric == "comments":
            comments_by_ws[ws_id] = int(qty or 0)
        elif metric == "messenger":
            messenger_by_ws[ws_id] = int(qty or 0)

    # Monthly scheduled_posts per workspace billing cycle
    month_start = today.replace(day=1)
    earliest_start = month_start
    cycle_starts: dict[uuid.UUID, date] = {}
    for ws_id in ws_ids:
        sub = subs_by_ws.get(ws_id)
        if sub is not None and sub.starts_at is not None:
            cs = ensure_utc(sub.starts_at).astimezone(DHAKA_TZ).date()
        else:
            cs = month_start
        cycle_starts[ws_id] = cs
        if cs < earliest_start:
            earliest_start = cs

    post_rows = db.execute(
        select(
            UsageRecord.workspace_id,
            UsageRecord.usage_date,
            UsageRecord.quantity,
        ).where(
            UsageRecord.workspace_id.in_(ws_ids),
            UsageRecord.metric == "scheduled_posts",
            UsageRecord.usage_date >= earliest_start,
            UsageRecord.usage_date <= today,
        )
    ).all()
    posts_by_ws: dict[uuid.UUID, int] = {}
    for ws_id, u_date, qty in post_rows:
        if u_date >= cycle_starts[ws_id]:
            posts_by_ws[ws_id] = posts_by_ws.get(ws_id, 0) + int(qty or 0)

    # Connected pages
    page_rows = db.execute(
        select(FacebookPage.workspace_id, func.count(FacebookPage.id))
        .where(FacebookPage.workspace_id.in_(ws_ids), FacebookPage.is_connected.is_(True))
        .group_by(FacebookPage.workspace_id)
    ).all()
    pages_by_ws = {r[0]: int(r[1]) for r in page_rows}

    # Team members (active explicit WorkspaceMembership rows UNION legacy unmaterialized active Users)
    membership_rows = db.execute(
        select(
            WorkspaceMembership.workspace_id,
            WorkspaceMembership.user_id,
            WorkspaceMembership.status,
        ).where(WorkspaceMembership.workspace_id.in_(ws_ids))
    ).all()
    explicit_active_by_ws: dict[uuid.UUID, set[uuid.UUID]] = {}
    all_member_by_ws: dict[uuid.UUID, set[uuid.UUID]] = {}
    for ws_id, user_id, m_status in membership_rows:
        all_member_by_ws.setdefault(ws_id, set()).add(user_id)
        if m_status == "active":
            explicit_active_by_ws.setdefault(ws_id, set()).add(user_id)

    legacy_user_rows = db.execute(
        select(User.workspace_id, User.id).where(
            User.workspace_id.in_(ws_ids),
            User.is_active.is_(True),
        )
    ).all()
    legacy_active_by_ws: dict[uuid.UUID, set[uuid.UUID]] = {}
    for ws_id, user_id in legacy_user_rows:
        legacy_active_by_ws.setdefault(ws_id, set()).add(user_id)

    team_by_ws = {
        ws_id: len(
            explicit_active_by_ws.get(ws_id, set())
            | (legacy_active_by_ws.get(ws_id, set()) - all_member_by_ws.get(ws_id, set()))
        )
        for ws_id in ws_ids
    }

    # Automation rules (comment + messenger)
    comment_rule_rows = db.execute(
        select(CommentReplyRule.workspace_id, func.count(CommentReplyRule.id))
        .where(CommentReplyRule.workspace_id.in_(ws_ids))
        .group_by(CommentReplyRule.workspace_id)
    ).all()
    messenger_rule_rows = db.execute(
        select(MessengerReplyRule.workspace_id, func.count(MessengerReplyRule.id))
        .where(MessengerReplyRule.workspace_id.in_(ws_ids))
        .group_by(MessengerReplyRule.workspace_id)
    ).all()
    rules_by_ws: dict[uuid.UUID, int] = {}
    for ws_id, cnt in comment_rule_rows:
        rules_by_ws[ws_id] = rules_by_ws.get(ws_id, 0) + int(cnt)
    for ws_id, cnt in messenger_rule_rows:
        rules_by_ws[ws_id] = rules_by_ws.get(ws_id, 0) + int(cnt)

    return {
        ws_id: {
            "comments_used": comments_by_ws.get(ws_id, 0),
            "messenger_used": messenger_by_ws.get(ws_id, 0),
            "scheduled_posts_used": posts_by_ws.get(ws_id, 0),
            "connected_pages": pages_by_ws.get(ws_id, 0),
            "team_members": team_by_ws.get(ws_id, 0),
            "automation_rules": rules_by_ws.get(ws_id, 0),
        }
        for ws_id in ws_ids
    }


ALLOWED_PLAN_LIMIT_KEYS = (
    "pages",
    "comments_per_day",
    "messenger_per_day",
    "team_members",
    "scheduled_posts_per_month",
    "automation_rules",
    "reply_history_days",
)


class AdminUpdateBillingPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=1000)
    monthly_price: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    is_active: Optional[bool] = None
    is_public: Optional[bool] = None
    sort_order: Optional[int] = Field(default=None, ge=0, le=100)
    limits: Optional[dict[str, Any]] = None
    features: Optional[dict[str, Any]] = None


def _serialize_admin_plan(plan: SubscriptionPlan, active_subscribers: int) -> dict[str, Any]:
    return {
        "id": str(plan.id),
        "slug": plan.slug,
        "name": plan.name,
        "description": plan.description,
        "monthly_price": _format_money(plan.monthly_price),
        "currency": plan.currency,
        "is_active": plan.is_active,
        "is_public": plan.is_public,
        "sort_order": plan.sort_order,
        "limits": dict(plan.limits or {}),
        "features": dict(plan.features or {}),
        "active_subscribers": active_subscribers,
    }


@router.get("/plans")
def list_admin_billing_plans(
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List the live SubscriptionPlan catalog with active subscriber counts."""
    _ = admin_user
    plans = list(
        db.scalars(select(SubscriptionPlan).order_by(SubscriptionPlan.sort_order.asc())).all()
    )
    active_counts_rows = db.execute(
        select(WorkspaceSubscription.plan_id, func.count(WorkspaceSubscription.id))
        .where(WorkspaceSubscription.status == "active")
        .group_by(WorkspaceSubscription.plan_id)
    ).all()
    active_counts = {row[0]: int(row[1]) for row in active_counts_rows}

    return {
        "currency": "BDT",
        "billing_cycle": "monthly",
        "items": [_serialize_admin_plan(p, active_counts.get(p.id, 0)) for p in plans],
    }


@router.patch("/plans/{plan_id}")
def update_admin_billing_plan(
    plan_id: uuid.UUID,
    payload: AdminUpdateBillingPlanRequest,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a live SubscriptionPlan (name, price, limits, features, visibility).

    Changes take effect immediately for quota checks and customer Billing views
    without modifying historical Invoice snapshots or past BillingPayment amounts.
    """
    plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.id == plan_id))
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription plan not found.",
        )

    provided = set(payload.model_fields_set)
    if not provided:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least one field to update.",
        )

    before_snapshot = {
        "name": plan.name,
        "description": plan.description,
        "monthly_price": str(plan.monthly_price),
        "is_active": plan.is_active,
        "is_public": plan.is_public,
        "sort_order": plan.sort_order,
        "limits": dict(plan.limits or {}),
        "features": dict(plan.features or {}),
    }

    is_free_slug = (plan.slug or "").lower() == "free"
    if "monthly_price" in provided and payload.monthly_price is not None:
        if is_free_slug and Decimal(payload.monthly_price) != Decimal("0.00"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The Free plan monthly price must remain ৳0.",
            )
        plan.monthly_price = Decimal(payload.monthly_price).quantize(Decimal("0.01"))

    if "is_active" in provided and payload.is_active is not None:
        if is_free_slug and not payload.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The Free fallback plan cannot be deactivated.",
            )
        plan.is_active = bool(payload.is_active)

    if "is_public" in provided and payload.is_public is not None:
        plan.is_public = bool(payload.is_public)

    if "sort_order" in provided and payload.sort_order is not None:
        plan.sort_order = int(payload.sort_order)

    if "name" in provided and payload.name is not None:
        cleaned_name = payload.name.strip()
        if not cleaned_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Plan name cannot be empty.",
            )
        plan.name = cleaned_name

    if "description" in provided:
        plan.description = payload.description.strip() if payload.description and payload.description.strip() else None

    if "limits" in provided and payload.limits is not None:
        new_limits = dict(plan.limits or {})
        for key, raw_val in payload.limits.items():
            if key not in ALLOWED_PLAN_LIMIT_KEYS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unsupported limit key: {key}.",
                )
            if isinstance(raw_val, bool) or not isinstance(raw_val, int):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Limit '{key}' must be an integer (-1 for Unlimited, 0 for Not included).",
                )
            if raw_val < -1 or raw_val > 10_000_000:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Limit '{key}' must be between -1 and 10,000,000.",
                )
            new_limits[key] = raw_val
        plan.limits = new_limits

    if "features" in provided and payload.features is not None:
        new_features = dict(plan.features or {})
        for key, raw_val in payload.features.items():
            cleaned_key = str(key).strip()
            if not cleaned_key or len(cleaned_key) > 64:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid feature key: {key}.",
                )
            if not isinstance(raw_val, bool):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Feature '{cleaned_key}' must be a boolean (true or false).",
                )
            new_features[cleaned_key] = raw_val
        plan.features = new_features

    after_snapshot = {
        "name": plan.name,
        "description": plan.description,
        "monthly_price": str(plan.monthly_price),
        "is_active": plan.is_active,
        "is_public": plan.is_public,
        "sort_order": plan.sort_order,
        "limits": dict(plan.limits or {}),
        "features": dict(plan.features or {}),
    }

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="admin_update_billing_plan",
        target_type="subscription_plan",
        target_id=str(plan.id),
        metadata={
            "plan_slug": plan.slug,
            "before": before_snapshot,
            "after": after_snapshot,
        },
    )
    db.commit()
    db.refresh(plan)

    active_count = int(
        db.scalar(
            select(func.count(WorkspaceSubscription.id)).where(
                WorkspaceSubscription.plan_id == plan.id,
                WorkspaceSubscription.status == "active",
            )
        )
        or 0
    )
    return _serialize_admin_plan(plan, active_count)


@router.get("/business-overview")
def get_business_overview(
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Platform-owner global business overview strictly backed by live database queries."""
    _ = admin_user
    now = datetime.now(timezone.utc)
    expire_due_subscriptions(db, now=now, commit=True)

    # 1. Core business counts
    total_users = int(db.scalar(select(func.count(User.id))) or 0)
    total_workspaces = int(db.scalar(select(func.count(Workspace.id))) or 0)
    total_connected_pages = int(
        db.scalar(select(func.count(FacebookPage.id)).where(FacebookPage.is_connected.is_(True))) or 0
    )

    active_subs = list(
        db.scalars(
            select(WorkspaceSubscription)
            .options(joinedload(WorkspaceSubscription.plan))
            .where(WorkspaceSubscription.status == "active")
        ).all()
    )
    active_sub_count = len(active_subs)
    expired_sub_count = int(
        db.scalar(
            select(func.count(WorkspaceSubscription.id)).where(
                WorkspaceSubscription.status == "expired"
            )
        )
        or 0
    )
    suspended_sub_ids = _get_suspended_subscription_ids(db, now=now)
    active_ws_ids_for_suspended = {s.workspace_id for s in active_subs}
    suspended_ws_count = 0
    if suspended_sub_ids:
        suspended_ws_rows = db.scalars(
            select(WorkspaceSubscription.workspace_id).where(
                WorkspaceSubscription.id.in_(suspended_sub_ids)
            )
        ).all()
        suspended_ws_count = len(set(suspended_ws_rows) - active_ws_ids_for_suspended)

    comp_sub_ids = get_complimentary_subscription_ids(db, [s.id for s in active_subs])
    slug_counts: dict[str, int] = {"free": 0, "pro": 0, "ultra": 0, "business": 0}
    mrr_dec = Decimal("0.00")
    active_ws_ids: set[uuid.UUID] = set()
    paid_active_count = 0
    for s in active_subs:
        active_ws_ids.add(s.workspace_id)
        if s.plan is not None:
            slug = (s.plan.slug or "").lower()
            slug_counts[slug] = slug_counts.get(slug, 0) + 1
            if Decimal(s.plan.monthly_price) > 0 and s.id not in comp_sub_ids:
                mrr_dec += Decimal(s.plan.monthly_price)
                paid_active_count += 1

    # Workspaces without an active paid/explicit sub are treated as Free tier users
    unsubscribed_ws_count = max(0, total_workspaces - len(active_ws_ids))
    free_plan_users = slug_counts.get("free", 0) + unsubscribed_ws_count

    pay_status_rows = db.execute(
        select(BillingPayment.status, func.count(BillingPayment.id))
        .group_by(BillingPayment.status)
    ).all()
    pay_counts = {row[0]: int(row[1]) for row in pay_status_rows}

    # 2. Revenue analytics (ONLY approved payments count as revenue)
    approved_payments = list(
        db.scalars(
            select(BillingPayment)
            .options(joinedload(BillingPayment.plan))
            .where(BillingPayment.status == "approved")
        ).all()
    )
    total_revenue = Decimal("0.00")
    current_month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    prev_month_end = current_month_start - timedelta(microseconds=1)
    prev_month_start = prev_month_end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    current_month_revenue = Decimal("0.00")
    previous_month_revenue = Decimal("0.00")
    rev_by_plan: dict[str, Decimal] = {}
    rev_by_method: dict[str, Decimal] = {}
    rev_by_month: dict[str, Decimal] = {}

    for p in approved_payments:
        amt = Decimal(p.amount)
        total_revenue += amt
        ref_dt = ensure_utc(p.reviewed_at or p.submitted_at)
        if ref_dt >= current_month_start:
            current_month_revenue += amt
        elif prev_month_start <= ref_dt < current_month_start:
            previous_month_revenue += amt

        p_name = p.plan.name if p.plan is not None else "Unknown"
        rev_by_plan[p_name] = rev_by_plan.get(p_name, Decimal("0.00")) + amt
        rev_by_method[p.payment_method] = rev_by_method.get(p.payment_method, Decimal("0.00")) + amt
        ym = ref_dt.strftime("%Y-%m")
        rev_by_month[ym] = rev_by_month.get(ym, Decimal("0.00")) + amt

    # Build last-6-months revenue series (0 where no verified payments)
    monthly_series: list[dict[str, Any]] = []
    cursor = current_month_start
    months_desc: list[str] = []
    for _ in range(6):
        months_desc.append(cursor.strftime("%Y-%m"))
        cursor = (cursor - timedelta(days=1)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for ym in reversed(months_desc):
        monthly_series.append({"month": ym, "revenue": _format_money(rev_by_month.get(ym, Decimal("0.00")))})

    # 3. Platform usage
    total_comments = int(
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                func.lower(ReplyLog.platform) == "comment",
                ReplyLog.status.in_(("replied", "success")),
            )
        )
        or 0
    )
    total_messenger = int(
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                func.lower(ReplyLog.platform) == "messenger",
                ReplyLog.status.in_(("replied", "success")),
            )
        )
        or 0
    )
    total_ai_replies = int(
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                ReplyLog.reply_mode == "ai_reply",
                ReplyLog.status.in_(("replied", "success")),
            )
        )
        or 0
    )
    total_executions = int(db.scalar(select(func.count(ReplyLog.id))) or 0)
    total_scheduled_posts = int(
        db.scalar(
            select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
                UsageRecord.metric == "scheduled_posts"
            )
        )
        or 0
    )
    all_workspaces = list(db.scalars(select(Workspace)).all())
    ws_map = {w.id: w for w in all_workspaces}
    subs_by_ws = {s.workspace_id: s for s in active_subs}
    free_plan = db.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.slug == "free",
            SubscriptionPlan.is_active.is_(True),
        )
    )
    usage_snapshots = _build_workspace_usage_snapshots(
        db,
        set(ws_map.keys()),
        subs_by_ws,
        now=now,
    )
    team_members_total = sum(snap.get("team_members", 0) for snap in usage_snapshots.values())
    metric_snapshot_keys = {
        "comments": "comments_used",
        "messenger": "messenger_used",
        "scheduled_posts": "scheduled_posts_used",
        "pages": "connected_pages",
        "team_members": "team_members",
        "automation_rules": "automation_rules",
    }
    customers_approaching_limits: list[dict[str, Any]] = []
    for ws_id, ws_obj in ws_map.items():
        sub = subs_by_ws.get(ws_id)
        eff_plan = sub.plan if (sub is not None and sub.plan is not None) else free_plan
        if eff_plan is None:
            continue
        snap = usage_snapshots.get(ws_id, {})
        for metric_key, snap_key in metric_snapshot_keys.items():
            limit_val = get_plan_limit(eff_plan, metric_key)
            if limit_val <= 0:
                continue
            used_val = int(snap.get(snap_key, 0))
            ratio = used_val / limit_val
            if ratio >= 0.8:
                customers_approaching_limits.append(
                    {
                        "workspace_id": str(ws_id),
                        "workspace_name": ws_obj.name,
                        "plan_name": eff_plan.name,
                        "plan_slug": eff_plan.slug,
                        "metric": metric_key,
                        "label": METRIC_CONFIG[metric_key]["label"],
                        "used": used_val,
                        "limit": limit_val,
                        "percent": round(ratio * 100, 1),
                        "at_limit": used_val >= limit_val,
                    }
                )
    customers_approaching_limits.sort(
        key=lambda r: (r["percent"], r["used"]),
        reverse=True,
    )
    customers_approaching_limits = customers_approaching_limits[:25]

    ws_usage_rows = db.execute(
        select(
            Workspace.id,
            Workspace.name,
            func.count(ReplyLog.id).label("total"),
        )
        .outerjoin(ReplyLog, ReplyLog.workspace_id == Workspace.id)
        .group_by(Workspace.id, Workspace.name)
        .order_by(func.count(ReplyLog.id).desc())
        .limit(10)
    ).all()

    fourteen_days_ago = now - timedelta(days=13)
    day_col = func.date(ReplyLog.created_at)
    daily_rows = db.execute(
        select(day_col.label("day"), func.count(ReplyLog.id).label("cnt"))
        .where(ReplyLog.created_at >= fourteen_days_ago.replace(hour=0, minute=0, second=0, microsecond=0))
        .group_by(day_col)
        .order_by(day_col)
    ).all()
    daily_map = {str(r.day): int(r.cnt) for r in daily_rows}
    daily_activity = []
    for i in range(14):
        d = (fourteen_days_ago + timedelta(days=i)).date().isoformat()
        daily_activity.append({"date": d, "count": daily_map.get(d, 0)})

    # 4. Business operations
    pending_rows = list(
        db.scalars(
            select(BillingPayment)
            .options(joinedload(BillingPayment.workspace), joinedload(BillingPayment.plan))
            .where(BillingPayment.status == "pending")
            .order_by(BillingPayment.submitted_at.asc())
            .limit(10)
        ).all()
    )
    recent_reg_rows = list(
        db.scalars(
            select(User)
            .options(joinedload(User.workspace))
            .order_by(User.created_at.desc())
            .limit(8)
        ).all()
    )
    recent_event_rows = list(
        db.scalars(
            select(SubscriptionEvent)
            .options(joinedload(SubscriptionEvent.workspace))
            .order_by(SubscriptionEvent.created_at.desc())
            .limit(10)
        ).all()
    )
    recent_pay_rows = list(
        db.scalars(
            select(BillingPayment)
            .options(joinedload(BillingPayment.workspace), joinedload(BillingPayment.plan))
            .order_by(BillingPayment.submitted_at.desc())
            .limit(10)
        ).all()
    )
    expiring_cutoff = now + timedelta(days=7)
    expiring_rows = list(
        db.scalars(
            select(WorkspaceSubscription)
            .options(joinedload(WorkspaceSubscription.workspace), joinedload(WorkspaceSubscription.plan))
            .where(
                WorkspaceSubscription.status == "active",
                WorkspaceSubscription.expires_at.is_not(None),
                WorkspaceSubscription.expires_at <= expiring_cutoff,
            )
            .order_by(WorkspaceSubscription.expires_at.asc())
            .limit(10)
        ).all()
    )
    rejected_rows = list(
        db.scalars(
            select(BillingPayment)
            .options(joinedload(BillingPayment.workspace), joinedload(BillingPayment.plan))
            .where(BillingPayment.status == "rejected")
            .order_by(BillingPayment.reviewed_at.desc())
            .limit(8)
        ).all()
    )

    methods = list_all_payment_methods(db)
    enabled_method_count = sum(1 for m in methods if is_payment_method_usable(m))
    queued_reminders_count = int(
        db.scalar(
            select(func.count(RenewalReminder.id)).where(
                RenewalReminder.delivery_status == "queued"
            )
        )
        or 0
    )
    alerts: list[dict[str, str]] = []
    if enabled_method_count == 0:
        alerts.append({
            "severity": "warning",
            "message": "No manual payment methods are configured and enabled yet (bKash/Nagad/IFIC).",
        })
    if pay_counts.get("pending", 0) > 0:
        alerts.append({
            "severity": "info",
            "message": f"{pay_counts['pending']} pending payment(s) awaiting manual verification.",
        })
    if expiring_rows:
        alerts.append({
            "severity": "info",
            "message": f"{len(expiring_rows)} active subscription(s) expire within the next 7 days.",
        })

    # Silence unused-import warnings for tables referenced in usage overview checks
    _ = (Comment, MessengerMessage)

    return {
        "currency": "BDT",
        "overview": {
            "total_users": total_users,
            "total_workspaces": total_workspaces,
            "total_connected_pages": total_connected_pages,
            "active_subscriptions": active_sub_count,
            "paid_active_subscriptions": paid_active_count,
            "complimentary_subscriptions": len(comp_sub_ids),
            "free_plan_users": free_plan_users,
            "pro_subscribers": slug_counts.get("pro", 0),
            "ultra_subscribers": slug_counts.get("ultra", 0),
            "business_subscribers": slug_counts.get("business", 0),
            "expired_subscriptions": expired_sub_count,
            "suspended_subscriptions": suspended_ws_count,
            "pending_payments": pay_counts.get("pending", 0),
            "approved_payments": pay_counts.get("approved", 0),
            "rejected_payments": pay_counts.get("rejected", 0),
        },
        "revenue": {
            "total_verified_revenue": _format_money(total_revenue),
            "current_month_revenue": _format_money(current_month_revenue),
            "previous_month_revenue": _format_money(previous_month_revenue),
            "mrr": _format_money(mrr_dec),
            "by_plan": [
                {"plan": k, "revenue": _format_money(v)}
                for k, v in sorted(rev_by_plan.items(), key=lambda x: x[1], reverse=True)
            ],
            "by_payment_method": [
                {"method": k, "revenue": _format_money(v)}
                for k, v in sorted(rev_by_method.items(), key=lambda x: x[1], reverse=True)
            ],
            "monthly_series": monthly_series,
        },
        "usage": {
            "total_comments_processed": total_comments,
            "total_messenger_replies": total_messenger,
            "total_ai_replies": total_ai_replies,
            "total_automation_executions": total_executions,
            "total_scheduled_posts": total_scheduled_posts,
            "team_members_total": team_members_total,
            "by_workspace": [
                {"workspace_id": str(r.id), "workspace": r.name, "total_actions": int(r.total)}
                for r in ws_usage_rows
            ],
            "by_plan": [
                {"plan": k, "subscribers": v}
                for k, v in (
                    ("Free", free_plan_users),
                    ("Pro", slug_counts.get("pro", 0)),
                    ("Ultra", slug_counts.get("ultra", 0)),
                    ("Business", slug_counts.get("business", 0)),
                )
            ],
            "daily_activity": daily_activity,
        },
        "operations": {
            "pending_approvals": [
                {
                    "id": str(p.id),
                    "workspace_name": p.workspace.name if p.workspace else None,
                    "plan_name": p.plan.name if p.plan else None,
                    "amount": _format_money(p.amount),
                    "payment_method": p.payment_method,
                    "transaction_id": p.transaction_id,
                    "submitted_at": ensure_utc(p.submitted_at).isoformat(),
                }
                for p in pending_rows
            ],
            "recent_registrations": [
                {
                    "id": str(u.id),
                    "email": u.email,
                    "full_name": u.full_name,
                    "workspace_name": u.workspace.name if u.workspace else None,
                    "created_at": ensure_utc(u.created_at).isoformat(),
                }
                for u in recent_reg_rows
            ],
            "recent_subscription_changes": [
                {
                    "id": str(ev.id),
                    "workspace_name": ev.workspace.name if ev.workspace else None,
                    "event_type": ev.event_type,
                    "previous_status": ev.previous_status,
                    "new_status": ev.new_status,
                    "created_at": ensure_utc(ev.created_at).isoformat(),
                }
                for ev in recent_event_rows
            ],
            "recent_payments": [
                {
                    "id": str(p.id),
                    "workspace_name": p.workspace.name if p.workspace else None,
                    "plan_name": p.plan.name if p.plan else None,
                    "amount": _format_money(p.amount),
                    "status": p.status,
                    "payment_method": p.payment_method,
                    "submitted_at": ensure_utc(p.submitted_at).isoformat(),
                }
                for p in recent_pay_rows
            ],
            "expiring_subscriptions": [
                {
                    "id": str(s.id),
                    "workspace_name": s.workspace.name if s.workspace else None,
                    "plan_name": s.plan.name if s.plan else None,
                    "expires_at": ensure_utc(s.expires_at).isoformat() if s.expires_at else None,
                }
                for s in expiring_rows
            ],
            "rejected_payments": [
                {
                    "id": str(p.id),
                    "workspace_name": p.workspace.name if p.workspace else None,
                    "plan_name": p.plan.name if p.plan else None,
                    "amount": _format_money(p.amount),
                    "rejection_reason": p.rejection_reason,
                    "reviewed_at": ensure_utc(p.reviewed_at).isoformat() if p.reviewed_at else None,
                }
                for p in rejected_rows
            ],
            "system_alerts": alerts,
            "queued_renewal_reminders": queued_reminders_count,
            "customers_approaching_limits": customers_approaching_limits,
        },
    }


@router.get("/customers")
def list_admin_billing_customers(
    search: Optional[str] = Query(default=None, max_length=120),
    plan: Optional[str] = Query(default=None),
    account_status: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Searchable Main Admin customer overview with live plan, expiry, and connected pages."""
    _ = admin_user
    stmt = (
        select(User)
        .options(joinedload(User.workspace))
        .where(User.role != "super_admin")
    )
    if search and search.strip():
        raw_q = search.strip()
        term = f"%{raw_q}%"
        clauses = [
            User.email.ilike(term),
            User.full_name.ilike(term),
            Workspace.name.ilike(term),
        ]
        try:
            parsed_uuid = uuid.UUID(raw_q)
            clauses.append(User.id == parsed_uuid)
            clauses.append(Workspace.id == parsed_uuid)
        except ValueError:
            pass
        stmt = stmt.join(Workspace, Workspace.id == User.workspace_id).where(or_(*clauses))
    if account_status and account_status != "all":
        stmt = stmt.where(User.status == account_status.strip().lower())

    users = list(db.scalars(stmt.order_by(User.created_at.desc())).all())
    ws_ids = {u.workspace_id for u in users}

    subs_by_ws: dict[uuid.UUID, WorkspaceSubscription] = {}
    comp_ids: set[uuid.UUID] = set()
    usage_by_ws: dict[uuid.UUID, dict[str, int]] = {}
    if ws_ids:
        active_subs = list(
            db.scalars(
                select(WorkspaceSubscription)
                .options(joinedload(WorkspaceSubscription.plan))
                .where(
                    WorkspaceSubscription.workspace_id.in_(ws_ids),
                    WorkspaceSubscription.status == "active",
                )
            ).all()
        )
        for s in active_subs:
            subs_by_ws[s.workspace_id] = s
        comp_ids = get_complimentary_subscription_ids(db, [s.id for s in active_subs])
        usage_by_ws = _build_workspace_usage_snapshots(db, ws_ids, subs_by_ws)

    items: list[dict[str, Any]] = []
    for u in users:
        sub = subs_by_ws.get(u.workspace_id)
        plan_slug = sub.plan.slug if sub and sub.plan else "free"
        plan_name = sub.plan.name if sub and sub.plan else "Free"
        if plan and plan != "all" and plan_slug != plan.strip().lower():
            continue
        is_comp = bool(sub is not None and sub.id in comp_ids)
        grant_type = get_subscription_grant_type(sub, complimentary_ids=comp_ids)
        snap = usage_by_ws.get(
            u.workspace_id,
            {
                "comments_used": 0,
                "messenger_used": 0,
                "scheduled_posts_used": 0,
                "connected_pages": 0,
                "team_members": 0,
                "automation_rules": 0,
            },
        )
        items.append(
            {
                "id": str(u.id),
                "email": u.email,
                "full_name": u.full_name,
                "workspace_id": str(u.workspace_id),
                "workspace_name": u.workspace.name if u.workspace else None,
                "account_status": u.status,
                "plan_slug": plan_slug,
                "plan_name": plan_name,
                "active_subscription_id": str(sub.id) if sub else None,
                "is_complimentary": is_comp,
                "grant_type": grant_type,
                "subscription_status": sub.status if sub else "free_fallback",
                "subscription_expires_at": (
                    ensure_utc(sub.expires_at).isoformat() if sub and sub.expires_at else None
                ),
                "subscription_no_expiry": bool(sub is not None and sub.expires_at is None),
                "comments_used": snap["comments_used"],
                "messenger_used": snap["messenger_used"],
                "scheduled_posts_used": snap["scheduled_posts_used"],
                "connected_pages": snap["connected_pages"],
                "team_members": snap["team_members"],
                "automation_rules": snap["automation_rules"],
                "usage": snap,
                "created_at": ensure_utc(u.created_at).isoformat(),
            }
        )

    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/subscriptions")
def list_admin_workspace_subscriptions(
    plan: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List all WorkspaceSubscription records with plan/status/workspace filters."""
    _ = admin_user
    stmt = (
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.workspace), joinedload(WorkspaceSubscription.plan))
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(WorkspaceSubscription.status == status_filter.strip().lower())
    if plan and plan != "all":
        stmt = stmt.join(SubscriptionPlan, SubscriptionPlan.id == WorkspaceSubscription.plan_id).where(
            SubscriptionPlan.slug == plan.strip().lower()
        )
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.join(Workspace, Workspace.id == WorkspaceSubscription.workspace_id).where(
            Workspace.name.ilike(term)
        )

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(WorkspaceSubscription.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    row_ws_ids = {s.workspace_id for s in rows}
    row_subs_by_ws: dict[uuid.UUID, WorkspaceSubscription] = {}
    if row_ws_ids:
        active_for_rows = list(
            db.scalars(
                select(WorkspaceSubscription)
                .options(joinedload(WorkspaceSubscription.plan))
                .where(
                    WorkspaceSubscription.workspace_id.in_(row_ws_ids),
                    WorkspaceSubscription.status == "active",
                )
            ).all()
        )
        for act in active_for_rows:
            row_subs_by_ws[act.workspace_id] = act
    usage_by_ws = _build_workspace_usage_snapshots(db, row_ws_ids, row_subs_by_ws)
    suspended_sub_ids = _get_suspended_subscription_ids(db)
    comp_sub_ids = get_complimentary_subscription_ids(db, [s.id for s in rows])

    return {
        "items": [
            {
                "id": str(s.id),
                "workspace_id": str(s.workspace_id),
                "workspace_name": s.workspace.name if s.workspace else None,
                "plan_id": str(s.plan_id),
                "plan_slug": s.plan.slug if s.plan else None,
                "plan_name": s.plan.name if s.plan else None,
                "status": s.status,
                "is_complimentary": s.id in comp_sub_ids,
                "grant_type": get_subscription_grant_type(s, complimentary_ids=comp_sub_ids),
                "is_suspended": s.id in suspended_sub_ids,
                "billing_cycle": s.billing_cycle,
                "starts_at": ensure_utc(s.starts_at).isoformat() if s.starts_at else None,
                "expires_at": ensure_utc(s.expires_at).isoformat() if s.expires_at else None,
                "cancelled_at": ensure_utc(s.cancelled_at).isoformat() if s.cancelled_at else None,
                "comments_used": usage_by_ws.get(s.workspace_id, {}).get("comments_used", 0),
                "messenger_used": usage_by_ws.get(s.workspace_id, {}).get("messenger_used", 0),
                "scheduled_posts_used": usage_by_ws.get(s.workspace_id, {}).get("scheduled_posts_used", 0),
                "connected_pages": usage_by_ws.get(s.workspace_id, {}).get("connected_pages", 0),
                "team_members": usage_by_ws.get(s.workspace_id, {}).get("team_members", 0),
                "automation_rules": usage_by_ws.get(s.workspace_id, {}).get("automation_rules", 0),
                "usage": usage_by_ws.get(
                    s.workspace_id,
                    {
                        "comments_used": 0,
                        "messenger_used": 0,
                        "scheduled_posts_used": 0,
                        "connected_pages": 0,
                        "team_members": 0,
                        "automation_rules": 0,
                    },
                ),
                "created_at": ensure_utc(s.created_at).isoformat(),
            }
            for s in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/subscriptions/{workspace_id}/history")
def get_admin_workspace_subscription_history(
    workspace_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return full subscription, event, and payment history for one workspace."""
    _ = admin_user
    subs = list(
        db.scalars(
            select(WorkspaceSubscription)
            .options(joinedload(WorkspaceSubscription.plan))
            .where(WorkspaceSubscription.workspace_id == workspace_id)
            .order_by(WorkspaceSubscription.created_at.desc())
        ).all()
    )
    payments = list(
        db.scalars(
            select(BillingPayment)
            .options(joinedload(BillingPayment.plan))
            .where(BillingPayment.workspace_id == workspace_id)
            .order_by(BillingPayment.submitted_at.desc())
        ).all()
    )
    return {
        "subscriptions": [_serialize_admin_subscription(s) for s in subs],
        "payments": [_serialize_admin_payment(p, include_detail=True) for p in payments],
    }


@router.post("/subscriptions/manage")
def manage_workspace_subscription(
    payload: AdminManageSubscriptionRequest,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Audited Main Admin manual subscription lifecycle controls.

    Supported actions:
    - assign_plan | upgrade | downgrade | activate_complimentary
    - extend | custom_expiry | suspend | reactivate | cancel
    """
    action = payload.action.strip().lower()
    effective_mode = (payload.effective_mode or "immediate").strip().lower()
    reason = payload.reason.strip()
    internal_note = payload.internal_note.strip() if payload.internal_note and payload.internal_note.strip() else None
    now = datetime.now(timezone.utc)

    if action not in SUPPORTED_MANAGE_ACTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported action. Use one of: {', '.join(SUPPORTED_MANAGE_ACTIONS)}.",
        )
    if effective_mode not in ("immediate", "next_cycle"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="effective_mode must be 'immediate' or 'next_cycle'.",
        )
    if not reason:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A reason is required.")
    if payload.no_expiry and action != "activate_complimentary":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="no_expiry is only supported for activate_complimentary.",
        )
    if payload.no_expiry and payload.custom_expires_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot specify both no_expiry and custom_expires_at.",
        )

    ws = db.scalar(select(Workspace).where(Workspace.id == payload.workspace_id))
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    active = get_active_subscription(db, ws.id, expire_if_due=True, now=now)
    prev_status = active.status if active else None
    prev_plan = active.plan.slug if active and active.plan else None
    months = payload.duration_months or 1

    if action in ("assign_plan", "upgrade", "downgrade", "activate_complimentary"):
        if payload.plan_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"plan_id is required for {action}.",
            )
        plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.id == payload.plan_id))
        if plan is None or not plan.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")

        is_complimentary = action == "activate_complimentary"
        if is_complimentary and is_free_plan(plan):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Complimentary grants are only available for paid plans (Pro, Ultra, Business).",
            )
        previous_was_paid = False
        previous_was_complimentary = False
        if active is not None:
            previous_was_complimentary = is_complimentary_subscription(db, active)
            previous_was_paid = bool(
                not previous_was_complimentary
                and active.plan is not None
                and not is_free_plan(active.plan)
            )
        event_type_map = {
            "activate_complimentary": COMPLIMENTARY_EVENT_TYPE,
            "assign_plan": "admin_plan_assigned",
            "upgrade": "admin_plan_upgraded",
            "downgrade": "admin_plan_downgraded",
        }
        audit_type_map = {
            "activate_complimentary": "admin_complimentary_subscription",
            "assign_plan": "admin_assign_plan_subscription",
            "upgrade": "admin_upgrade_subscription",
            "downgrade": "admin_downgrade_subscription",
        }

        schedule_next_cycle = (
            effective_mode == "next_cycle"
            and active is not None
            and active.expires_at is not None
            and ensure_utc(active.expires_at) > now
        )

        if schedule_next_cycle:
            sub_starts_at = ensure_utc(active.expires_at)
            sub_expires_at: Optional[datetime] = (
                None
                if payload.no_expiry
                else (
                    ensure_utc(payload.custom_expires_at)
                    if payload.custom_expires_at is not None
                    else add_calendar_months(sub_starts_at, months)
                )
            )
            if sub_expires_at is not None and sub_expires_at <= sub_starts_at:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="custom_expires_at must be after the scheduled start date.",
                )
            new_status = "pending"
            resp_status = "scheduled"
        else:
            if active is not None:
                active.status = "cancelled"
                active.cancelled_at = now
                db.flush()
            sub_starts_at = ensure_utc(payload.starts_at) if payload.starts_at is not None else now
            sub_expires_at = (
                None
                if payload.no_expiry
                else (
                    ensure_utc(payload.custom_expires_at)
                    if payload.custom_expires_at is not None
                    else add_calendar_months(sub_starts_at, months)
                )
            )
            if sub_expires_at is not None and sub_expires_at <= sub_starts_at:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="custom_expires_at must be after starts_at.",
                )
            new_status = "active"
            resp_status = "activated"

        new_sub = WorkspaceSubscription(
            workspace_id=ws.id,
            plan_id=plan.id,
            status=new_status,
            billing_cycle="monthly",
            starts_at=sub_starts_at,
            expires_at=sub_expires_at,
        )
        db.add(new_sub)
        db.flush()
        meta: dict[str, Any] = {
            "reason": reason,
            "previous_plan": prev_plan,
            "previous_subscription_id": str(active.id) if active else None,
            "previous_was_paid": previous_was_paid,
            "previous_was_complimentary": previous_was_complimentary,
            "new_plan": plan.slug,
            "duration_months": None if payload.no_expiry else (None if payload.custom_expires_at else months),
            "no_expiry": bool(payload.no_expiry),
            "effective_mode": "next_cycle" if schedule_next_cycle else "immediate",
            "starts_at": sub_starts_at.isoformat(),
            "expires_at": sub_expires_at.isoformat() if sub_expires_at else None,
        }
        if internal_note:
            meta["internal_note"] = internal_note
        if is_complimentary:
            meta["complimentary"] = True
            meta["grant_type"] = "complimentary"
            meta["payment_amount"] = 0
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=new_sub.id,
            event_type=event_type_map[action],
            previous_status=prev_status,
            new_status=new_status,
            actor_id=admin_user.id,
            metadata=meta,
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type=audit_type_map[action],
            target_type="workspace_subscription",
            target_id=str(new_sub.id),
            metadata={"workspace_id": str(ws.id), **meta},
        )
        db.commit()
        db.refresh(new_sub)
        new_sub.plan = plan
        serialized_new = _serialize_admin_subscription(new_sub)
        if is_complimentary:
            serialized_new["is_complimentary"] = True
            serialized_new["grant_type"] = "complimentary"
            serialized_new["payment_amount"] = 0
            serialized_new["no_expiry"] = bool(payload.no_expiry)
        return {
            "status": resp_status,
            "effective_mode": meta["effective_mode"],
            "subscription": serialized_new,
        }

    if action == "revoke_complimentary":
        if active is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active subscription found to revoke.",
            )
        if not is_complimentary_subscription(db, active):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only complimentary subscriptions can be revoked here. Paid subscriptions are protected.",
            )
        active.status = "cancelled"
        active.cancelled_at = now
        meta = {
            "reason": reason,
            "plan": prev_plan,
            "complimentary": True,
            "grant_type": "complimentary",
            "revoked_at": now.isoformat(),
        }
        if internal_note:
            meta["internal_note"] = internal_note
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=active.id,
            event_type=COMPLIMENTARY_REVOKED_EVENT_TYPE,
            previous_status=prev_status,
            new_status="cancelled",
            actor_id=admin_user.id,
            metadata=meta,
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type="admin_revoke_complimentary_subscription",
            target_type="workspace_subscription",
            target_id=str(active.id),
            metadata={"workspace_id": str(ws.id), **meta},
        )
        db.commit()
        serialized_revoked = _serialize_admin_subscription(active)
        serialized_revoked["is_complimentary"] = True
        serialized_revoked["grant_type"] = "complimentary"
        return {"status": "revoked", "subscription": serialized_revoked}

    if action == "extend":
        if active is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active subscription found to extend.",
            )
        if active.expires_at is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A subscription with no expiry cannot be extended.",
            )
        base_end = (
            ensure_utc(active.expires_at)
            if ensure_utc(active.expires_at) > now
            else now
        )
        new_end = add_calendar_months(base_end, months)
        active.expires_at = new_end
        is_comp_active = is_complimentary_subscription(db, active)
        meta = {
            "reason": reason,
            "plan": prev_plan,
            "duration_months": months,
            "new_expires_at": new_end.isoformat(),
        }
        if internal_note:
            meta["internal_note"] = internal_note
        if is_comp_active:
            meta["complimentary"] = True
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=active.id,
            event_type="admin_subscription_extended",
            previous_status="active",
            new_status="active",
            actor_id=admin_user.id,
            metadata=meta,
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type="admin_extend_subscription",
            target_type="workspace_subscription",
            target_id=str(active.id),
            metadata={"workspace_id": str(ws.id), **meta},
        )
        db.commit()
        return {"status": "extended", "subscription": _serialize_admin_subscription(active)}

    if action == "custom_expiry":
        if active is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active subscription found to update expiry.",
            )
        if payload.custom_expires_at is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="custom_expires_at is required for custom_expiry.",
            )
        new_end = ensure_utc(payload.custom_expires_at)
        ref_start = ensure_utc(active.starts_at) if active.starts_at else now
        if new_end <= ref_start:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="custom_expires_at must be after the subscription start date.",
            )
        prev_end = ensure_utc(active.expires_at).isoformat() if active.expires_at else None
        active.expires_at = new_end
        meta = {
            "reason": reason,
            "plan": prev_plan,
            "previous_expires_at": prev_end,
            "new_expires_at": new_end.isoformat(),
        }
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=active.id,
            event_type="admin_subscription_custom_expiry",
            previous_status="active",
            new_status="active",
            actor_id=admin_user.id,
            metadata=meta,
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type="admin_custom_expiry_subscription",
            target_type="workspace_subscription",
            target_id=str(active.id),
            metadata={"workspace_id": str(ws.id), **meta},
        )
        db.commit()
        return {"status": "updated", "subscription": _serialize_admin_subscription(active)}

    if action == "reactivate":
        if active is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Workspace already has an active subscription.",
            )
        latest_sub = db.scalar(
            select(WorkspaceSubscription)
            .options(joinedload(WorkspaceSubscription.plan))
            .where(WorkspaceSubscription.workspace_id == ws.id)
            .order_by(WorkspaceSubscription.created_at.desc())
            .limit(1)
        )
        target_plan: Optional[SubscriptionPlan] = None
        if payload.plan_id is not None:
            target_plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.id == payload.plan_id))
        elif latest_sub is not None and latest_sub.plan is not None:
            target_plan = latest_sub.plan
        if target_plan is None or not target_plan.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No eligible plan found to reactivate. Specify plan_id.",
            )
        sub_starts_at = ensure_utc(payload.starts_at) if payload.starts_at is not None else now
        sub_expires_at = (
            ensure_utc(payload.custom_expires_at)
            if payload.custom_expires_at is not None
            else add_calendar_months(sub_starts_at, months)
        )
        if sub_expires_at <= sub_starts_at:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="custom_expires_at must be after starts_at.",
            )
        reactivated = WorkspaceSubscription(
            workspace_id=ws.id,
            plan_id=target_plan.id,
            status="active",
            billing_cycle="monthly",
            starts_at=sub_starts_at,
            expires_at=sub_expires_at,
        )
        db.add(reactivated)
        db.flush()
        meta = {
            "reason": reason,
            "previous_subscription_id": str(latest_sub.id) if latest_sub else None,
            "previous_status": latest_sub.status if latest_sub else None,
            "new_plan": target_plan.slug,
            "duration_months": months,
            "starts_at": sub_starts_at.isoformat(),
            "expires_at": sub_expires_at.isoformat(),
        }
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=reactivated.id,
            event_type="admin_subscription_reactivated",
            previous_status=latest_sub.status if latest_sub else None,
            new_status="active",
            actor_id=admin_user.id,
            metadata=meta,
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type="admin_reactivate_subscription",
            target_type="workspace_subscription",
            target_id=str(reactivated.id),
            metadata={"workspace_id": str(ws.id), **meta},
        )
        db.commit()
        db.refresh(reactivated)
        reactivated.plan = target_plan
        return {"status": "reactivated", "subscription": _serialize_admin_subscription(reactivated)}

    if action in ("suspend", "cancel"):
        if active is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No active subscription found to {action}.",
            )
        active.status = "cancelled"
        active.cancelled_at = now
        ev_type = (
            "admin_subscription_suspended"
            if action == "suspend"
            else "admin_subscription_cancelled"
        )
        meta = {"reason": reason, "plan": prev_plan}
        if action == "suspend":
            meta["suspended"] = True
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=active.id,
            event_type=ev_type,
            previous_status=prev_status,
            new_status="cancelled",
            actor_id=admin_user.id,
            metadata=meta,
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type=f"admin_{action}_subscription",
            target_type="workspace_subscription",
            target_id=str(active.id),
            metadata={"workspace_id": str(ws.id), **meta},
        )
        db.commit()
        return {
            "status": "suspended" if action == "suspend" else "cancelled",
            "subscription": _serialize_admin_subscription(active),
        }

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported action. Use one of: {', '.join(SUPPORTED_MANAGE_ACTIONS)}.",
    )


def _serialize_admin_invoice(inv: Invoice) -> dict[str, Any]:
    return {
        "id": str(inv.id),
        "invoice_number": inv.invoice_number,
        "workspace_id": str(inv.workspace_id),
        "workspace_name": inv.workspace_name,
        "subscription_id": str(inv.subscription_id) if inv.subscription_id else None,
        "payment_id": str(inv.payment_id) if inv.payment_id else None,
        "customer_name": inv.customer_name,
        "customer_email": inv.customer_email,
        "plan_name": inv.plan_name,
        "plan_slug": inv.plan_slug,
        "payment_method": inv.payment_method,
        "transaction_id": inv.transaction_id,
        "payment_status": inv.payment_status,
        "amount": _format_money(inv.amount),
        "currency": inv.currency,
        "status": inv.status,
        "billing_period_start": (
            ensure_utc(inv.billing_period_start).isoformat() if inv.billing_period_start else None
        ),
        "billing_period_end": (
            ensure_utc(inv.billing_period_end).isoformat() if inv.billing_period_end else None
        ),
        "issued_at": ensure_utc(inv.issued_at).isoformat() if inv.issued_at else None,
        "business_name": inv.business_name,
        "pdf_supported": False,
    }


@router.get("/invoices")
def list_all_admin_invoices(
    search: Optional[str] = Query(default=None, max_length=128),
    workspace_id: Optional[uuid.UUID] = Query(default=None),
    plan: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List immutable billing invoices across all workspaces (Main Admin only)."""
    _ = admin_user
    rows, total = list_admin_invoices(
        db,
        search=search,
        workspace_id=workspace_id,
        plan_slug=plan,
        date_from=date_from,
        date_to=date_to,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "pdf_supported": False,
        "items": [_serialize_admin_invoice(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/invoices/{invoice_id}")
def get_admin_invoice(
    invoice_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return full immutable invoice snapshot (Main Admin only)."""
    _ = admin_user
    try:
        inv = get_admin_invoice_detail(db, invoice_id)
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return _serialize_admin_invoice(inv)


# =====================================================================
# MAIN ADMIN COMPLIMENTARY PLANS (ZERO-PAYMENT GRANTS)
# =====================================================================


def _pick_primary_workspace_customer(users: list[User]) -> Optional[User]:
    if not users:
        return None
    for u in users:
        if u.role == "customer_admin":
            return u
    return users[0]


def _load_complimentary_context(
    db: Session,
    comp_subs: list[WorkspaceSubscription],
) -> tuple[
    dict[uuid.UUID, SubscriptionEvent],
    dict[uuid.UUID, SubscriptionEvent],
    dict[uuid.UUID, User],
    dict[uuid.UUID, Optional[User]],
]:
    """Batch-load grant events, revoke events, actors, and primary workspace customers."""
    if not comp_subs:
        return {}, {}, {}, {}

    sub_ids = [s.id for s in comp_subs]
    ws_ids = {s.workspace_id for s in comp_subs}

    events = list(
        db.scalars(
            select(SubscriptionEvent)
            .where(
                SubscriptionEvent.subscription_id.in_(sub_ids),
                SubscriptionEvent.event_type.in_(
                    (COMPLIMENTARY_EVENT_TYPE, COMPLIMENTARY_REVOKED_EVENT_TYPE)
                ),
            )
            .order_by(SubscriptionEvent.created_at.asc())
        ).all()
    )
    grant_event_by_sub: dict[uuid.UUID, SubscriptionEvent] = {}
    revoke_event_by_sub: dict[uuid.UUID, SubscriptionEvent] = {}
    actor_ids: set[uuid.UUID] = set()
    for ev in events:
        if ev.subscription_id is None:
            continue
        if ev.event_type == COMPLIMENTARY_EVENT_TYPE and ev.subscription_id not in grant_event_by_sub:
            grant_event_by_sub[ev.subscription_id] = ev
        elif ev.event_type == COMPLIMENTARY_REVOKED_EVENT_TYPE:
            revoke_event_by_sub[ev.subscription_id] = ev
        if ev.actor_id is not None:
            actor_ids.add(ev.actor_id)

    actors_by_id: dict[uuid.UUID, User] = {}
    if actor_ids:
        for actor in db.scalars(select(User).where(User.id.in_(actor_ids))).all():
            actors_by_id[actor.id] = actor

    ws_users = list(
        db.scalars(
            select(User)
            .where(User.workspace_id.in_(ws_ids))
            .order_by(User.created_at.asc())
        ).all()
    )
    users_by_ws: dict[uuid.UUID, list[User]] = {}
    for u in ws_users:
        users_by_ws.setdefault(u.workspace_id, []).append(u)
    primary_customer_by_ws = {
        ws_id: _pick_primary_workspace_customer(u_list)
        for ws_id, u_list in users_by_ws.items()
    }
    return grant_event_by_sub, revoke_event_by_sub, actors_by_id, primary_customer_by_ws


def _serialize_complimentary_grant(
    sub: WorkspaceSubscription,
    *,
    grant_event: Optional[SubscriptionEvent],
    revoke_event: Optional[SubscriptionEvent],
    actors_by_id: dict[uuid.UUID, User],
    customer: Optional[User],
    include_plan_details: bool = False,
) -> dict[str, Any]:
    grant_meta = dict(grant_event.event_metadata or {}) if grant_event else {}
    revoke_meta = dict(revoke_event.event_metadata or {}) if revoke_event else {}
    grant_actor = actors_by_id.get(grant_event.actor_id) if grant_event and grant_event.actor_id else None
    revoke_actor = actors_by_id.get(revoke_event.actor_id) if revoke_event and revoke_event.actor_id else None

    display_status = "revoked" if (sub.status == "cancelled" and revoke_event is not None) else sub.status
    data: dict[str, Any] = {
        "id": str(sub.id),
        "workspace_id": str(sub.workspace_id),
        "workspace_name": sub.workspace.name if sub.workspace else None,
        "customer_id": str(customer.id) if customer else None,
        "customer_email": customer.email if customer else None,
        "customer_name": customer.full_name if customer else None,
        "plan_id": str(sub.plan_id),
        "plan_slug": sub.plan.slug if sub.plan else None,
        "plan_name": sub.plan.name if sub.plan else None,
        "plan_monthly_price": _format_money(sub.plan.monthly_price) if sub.plan else 0,
        "granted_by_id": str(grant_actor.id) if grant_actor else None,
        "granted_by_email": grant_actor.email if grant_actor else None,
        "granted_by_name": grant_actor.full_name if grant_actor else None,
        "starts_at": ensure_utc(sub.starts_at).isoformat() if sub.starts_at else None,
        "expires_at": ensure_utc(sub.expires_at).isoformat() if sub.expires_at else None,
        "no_expiry": sub.expires_at is None,
        "cancelled_at": ensure_utc(sub.cancelled_at).isoformat() if sub.cancelled_at else None,
        "remaining_days": calculate_remaining_days(sub.expires_at) if sub.status == "active" else 0,
        "status": display_status,
        "raw_status": sub.status,
        "reason": grant_meta.get("reason") or "",
        "internal_note": grant_meta.get("internal_note"),
        "duration_months": grant_meta.get("duration_months"),
        "previous_plan": grant_meta.get("previous_plan"),
        "previous_was_paid": bool(grant_meta.get("previous_was_paid", False)),
        "revoke_reason": revoke_meta.get("reason") if revoke_event else None,
        "revoked_by_email": revoke_actor.email if revoke_actor else None,
        "payment_amount": 0,
        "grant_type": "complimentary",
        "is_complimentary": True,
        "created_at": ensure_utc(sub.created_at).isoformat(),
    }
    if include_plan_details and sub.plan is not None:
        data["plan_limits"] = dict(sub.plan.limits or {})
        data["plan_features"] = dict(sub.plan.features or {})
    return data


@router.get("/complimentary/summary")
def get_complimentary_summary(
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summary KPIs for complimentary plans (strictly separated from paid subscriptions)."""
    _ = admin_user
    now = datetime.now(timezone.utc)
    expire_due_subscriptions(db, now=now, commit=True)

    comp_ids = get_complimentary_subscription_ids(db)
    comp_subs: list[WorkspaceSubscription] = []
    if comp_ids:
        comp_subs = list(
            db.scalars(
                select(WorkspaceSubscription)
                .options(joinedload(WorkspaceSubscription.plan))
                .where(WorkspaceSubscription.id.in_(comp_ids))
            ).all()
        )

    revoked_ids = get_revoked_complimentary_ids(db, comp_ids)
    expiring_cutoff = now + timedelta(days=7)

    active_comp = [s for s in comp_subs if s.status == "active"]
    expiring_soon = sum(
        1
        for s in active_comp
        if s.expires_at is not None and ensure_utc(s.expires_at) <= expiring_cutoff
    )
    no_expiry_active = sum(1 for s in active_comp if s.expires_at is None)
    expired_comp = sum(1 for s in comp_subs if s.status == "expired")
    revoked_comp = sum(1 for s in comp_subs if s.status == "cancelled" and s.id in revoked_ids)
    distinct_customers = len({s.workspace_id for s in comp_subs})

    # Active non-complimentary paid-tier subscriptions for contrast
    active_all = list(
        db.scalars(
            select(WorkspaceSubscription)
            .options(joinedload(WorkspaceSubscription.plan))
            .where(WorkspaceSubscription.status == "active")
        ).all()
    )
    active_paid_count = sum(
        1
        for s in active_all
        if s.id not in comp_ids and s.plan is not None and not is_free_plan(s.plan)
    )

    return {
        "total_complimentary": len(comp_subs),
        "active_complimentary": len(active_comp),
        "expiring_soon": expiring_soon,
        "no_expiry_active": no_expiry_active,
        "expired_complimentary": expired_comp,
        "revoked_complimentary": revoked_comp,
        "total_customers": distinct_customers,
        "active_paid_subscriptions": active_paid_count,
    }


@router.get("/complimentary")
def list_complimentary_grants(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    plan: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List complimentary grant history with search, status, and plan filters."""
    _ = admin_user
    now = datetime.now(timezone.utc)
    expire_due_subscriptions(db, now=now, commit=True)

    comp_ids = get_complimentary_subscription_ids(db)
    if not comp_ids:
        return {"items": [], "total": 0, "page": page, "page_size": page_size}

    stmt = (
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.workspace), joinedload(WorkspaceSubscription.plan))
        .where(WorkspaceSubscription.id.in_(comp_ids))
        .order_by(WorkspaceSubscription.created_at.desc())
    )
    comp_subs = list(db.scalars(stmt).all())
    grant_by_sub, revoke_by_sub, actors_by_id, customer_by_ws = _load_complimentary_context(
        db, comp_subs
    )

    norm_status = (status_filter or "").strip().lower()
    norm_plan = (plan or "").strip().lower()
    raw_q = (search or "").strip().lower()

    items: list[dict[str, Any]] = []
    for sub in comp_subs:
        row = _serialize_complimentary_grant(
            sub,
            grant_event=grant_by_sub.get(sub.id),
            revoke_event=revoke_by_sub.get(sub.id),
            actors_by_id=actors_by_id,
            customer=customer_by_ws.get(sub.workspace_id),
        )
        if norm_status and norm_status != "all" and row["status"] != norm_status:
            continue
        if norm_plan and norm_plan != "all" and (row["plan_slug"] or "").lower() != norm_plan:
            continue
        if raw_q:
            haystack = " ".join(
                str(v or "").lower()
                for v in (
                    row["customer_email"],
                    row["customer_name"],
                    row["customer_id"],
                    row["workspace_name"],
                    row["workspace_id"],
                    row["reason"],
                    row["plan_name"],
                    row["granted_by_email"],
                )
            )
            if raw_q not in haystack:
                continue
        items.append(row)

    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/complimentary/{subscription_id}")
def get_complimentary_grant_detail(
    subscription_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return full details and lifecycle timeline for one complimentary grant."""
    _ = admin_user
    sub = db.scalar(
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.workspace), joinedload(WorkspaceSubscription.plan))
        .where(WorkspaceSubscription.id == subscription_id)
    )
    if sub is None or not is_complimentary_subscription(db, sub):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Complimentary subscription not found.",
        )

    grant_by_sub, revoke_by_sub, actors_by_id, customer_by_ws = _load_complimentary_context(
        db, [sub]
    )
    detail = _serialize_complimentary_grant(
        sub,
        grant_event=grant_by_sub.get(sub.id),
        revoke_event=revoke_by_sub.get(sub.id),
        actors_by_id=actors_by_id,
        customer=customer_by_ws.get(sub.workspace_id),
        include_plan_details=True,
    )

    timeline = list(
        db.scalars(
            select(SubscriptionEvent)
            .where(SubscriptionEvent.subscription_id == sub.id)
            .order_by(SubscriptionEvent.created_at.desc())
        ).all()
    )
    extra_actor_ids = {ev.actor_id for ev in timeline if ev.actor_id and ev.actor_id not in actors_by_id}
    if extra_actor_ids:
        for actor in db.scalars(select(User).where(User.id.in_(extra_actor_ids))).all():
            actors_by_id[actor.id] = actor

    detail["events"] = [
        {
            "id": str(ev.id),
            "event_type": ev.event_type,
            "previous_status": ev.previous_status,
            "new_status": ev.new_status,
            "actor_email": actors_by_id[ev.actor_id].email if ev.actor_id in actors_by_id else None,
            "metadata": dict(ev.event_metadata or {}),
            "created_at": ensure_utc(ev.created_at).isoformat(),
        }
        for ev in timeline
    ]
    return detail

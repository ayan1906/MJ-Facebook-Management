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
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerMessage
from app.models.reply_log import ReplyLog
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
    add_one_calendar_month,
    calculate_monthly_period,
    ensure_utc,
    expire_due_subscriptions,
    get_active_subscription,
    is_free_plan,
    record_subscription_event,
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


class AdminManageSubscriptionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    action: str = Field(min_length=1, max_length=32)  # activate_complimentary | extend | suspend | cancel
    plan_id: Optional[uuid.UUID] = None
    reason: str = Field(min_length=3, max_length=1000)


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
        "items": [
            {
                "id": str(p.id),
                "slug": p.slug,
                "name": p.name,
                "description": p.description,
                "monthly_price": _format_money(p.monthly_price),
                "currency": p.currency,
                "is_active": p.is_active,
                "is_public": p.is_public,
                "sort_order": p.sort_order,
                "limits": dict(p.limits or {}),
                "features": dict(p.features or {}),
                "active_subscribers": active_counts.get(p.id, 0),
            }
            for p in plans
        ],
    }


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

    slug_counts: dict[str, int] = {"free": 0, "pro": 0, "ultra": 0, "business": 0}
    mrr_dec = Decimal("0.00")
    active_ws_ids: set[uuid.UUID] = set()
    for s in active_subs:
        active_ws_ids.add(s.workspace_id)
        if s.plan is not None:
            slug = (s.plan.slug or "").lower()
            slug_counts[slug] = slug_counts.get(slug, 0) + 1
            if Decimal(s.plan.monthly_price) > 0:
                mrr_dec += Decimal(s.plan.monthly_price)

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
            "free_plan_users": free_plan_users,
            "pro_subscribers": slug_counts.get("pro", 0),
            "ultra_subscribers": slug_counts.get("ultra", 0),
            "business_subscribers": slug_counts.get("business", 0),
            "expired_subscriptions": expired_sub_count,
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
        term = f"%{search.strip()}%"
        stmt = stmt.join(Workspace, Workspace.id == User.workspace_id).where(
            or_(
                User.email.ilike(term),
                User.full_name.ilike(term),
                Workspace.name.ilike(term),
            )
        )
    if account_status and account_status != "all":
        stmt = stmt.where(User.status == account_status.strip().lower())

    users = list(db.scalars(stmt.order_by(User.created_at.desc())).all())
    ws_ids = {u.workspace_id for u in users}

    subs_by_ws: dict[uuid.UUID, WorkspaceSubscription] = {}
    pages_by_ws: dict[uuid.UUID, int] = {}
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
        page_rows = db.execute(
            select(FacebookPage.workspace_id, func.count(FacebookPage.id))
            .where(FacebookPage.workspace_id.in_(ws_ids), FacebookPage.is_connected.is_(True))
            .group_by(FacebookPage.workspace_id)
        ).all()
        pages_by_ws = {r[0]: int(r[1]) for r in page_rows}

    items: list[dict[str, Any]] = []
    for u in users:
        sub = subs_by_ws.get(u.workspace_id)
        plan_slug = sub.plan.slug if sub and sub.plan else "free"
        plan_name = sub.plan.name if sub and sub.plan else "Free"
        if plan and plan != "all" and plan_slug != plan.strip().lower():
            continue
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
                "subscription_status": sub.status if sub else "free_fallback",
                "subscription_expires_at": (
                    ensure_utc(sub.expires_at).isoformat() if sub and sub.expires_at else None
                ),
                "connected_pages": pages_by_ws.get(u.workspace_id, 0),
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
                "billing_cycle": s.billing_cycle,
                "starts_at": ensure_utc(s.starts_at).isoformat() if s.starts_at else None,
                "expires_at": ensure_utc(s.expires_at).isoformat() if s.expires_at else None,
                "cancelled_at": ensure_utc(s.cancelled_at).isoformat() if s.cancelled_at else None,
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
    """Audited Main Admin manual subscription actions.

    Supported actions:
    - activate_complimentary: explicit audited complimentary override (requires plan_id + reason)
    - extend: extend current active subscription by one calendar month
    - suspend / cancel: cancel current active subscription with reason
    """
    action = payload.action.strip().lower()
    reason = payload.reason.strip()
    now = datetime.now(timezone.utc)
    if not reason:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A reason is required.")

    ws = db.scalar(select(Workspace).where(Workspace.id == payload.workspace_id))
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    active = get_active_subscription(db, ws.id, expire_if_due=True, now=now)
    prev_status = active.status if active else None
    prev_plan = active.plan.slug if active and active.plan else None

    if action == "activate_complimentary":
        if payload.plan_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="plan_id is required for activate_complimentary.",
            )
        plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.id == payload.plan_id))
        if plan is None or not plan.is_active:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
        if active is not None:
            active.status = "cancelled"
            active.cancelled_at = now
            db.flush()
        starts_at, expires_at = calculate_monthly_period(now)
        new_sub = WorkspaceSubscription(
            workspace_id=ws.id,
            plan_id=plan.id,
            status="active",
            billing_cycle="monthly",
            starts_at=starts_at,
            expires_at=expires_at,
        )
        db.add(new_sub)
        db.flush()
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=new_sub.id,
            event_type="admin_complimentary_activation",
            previous_status=prev_status,
            new_status="active",
            actor_id=admin_user.id,
            metadata={"reason": reason, "previous_plan": prev_plan, "new_plan": plan.slug, "complimentary": True},
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type="admin_complimentary_subscription",
            target_type="workspace_subscription",
            target_id=str(new_sub.id),
            metadata={"workspace_id": str(ws.id), "reason": reason, "previous_plan": prev_plan, "new_plan": plan.slug},
        )
        db.commit()
        db.refresh(new_sub)
        new_sub.plan = plan
        return {"status": "activated", "subscription": _serialize_admin_subscription(new_sub)}

    if action == "extend":
        if active is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active subscription found to extend.",
            )
        base_end = ensure_utc(active.expires_at) if active.expires_at and ensure_utc(active.expires_at) > now else now
        new_end = add_one_calendar_month(base_end)
        active.expires_at = new_end
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=active.id,
            event_type="admin_subscription_extended",
            previous_status="active",
            new_status="active",
            actor_id=admin_user.id,
            metadata={"reason": reason, "plan": prev_plan, "new_expires_at": new_end.isoformat()},
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type="admin_extend_subscription",
            target_type="workspace_subscription",
            target_id=str(active.id),
            metadata={"workspace_id": str(ws.id), "reason": reason, "new_expires_at": new_end.isoformat()},
        )
        db.commit()
        return {"status": "extended", "subscription": _serialize_admin_subscription(active)}

    if action in ("suspend", "cancel"):
        if active is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active subscription found to cancel.",
            )
        active.status = "cancelled"
        active.cancelled_at = now
        record_subscription_event(
            db,
            workspace_id=ws.id,
            subscription_id=active.id,
            event_type=f"admin_subscription_{action}led" if action == "cancel" else "admin_subscription_suspended",
            previous_status=prev_status,
            new_status="cancelled",
            actor_id=admin_user.id,
            metadata={"reason": reason, "plan": prev_plan},
        )
        record_audit_log(
            db,
            admin_user_id=admin_user.id,
            action_type=f"admin_{action}_subscription",
            target_type="workspace_subscription",
            target_id=str(active.id),
            metadata={"workspace_id": str(ws.id), "reason": reason, "previous_plan": prev_plan},
        )
        db.commit()
        return {"status": "cancelled", "subscription": _serialize_admin_subscription(active)}

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported action. Use activate_complimentary, extend, suspend, or cancel.",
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

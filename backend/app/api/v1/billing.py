from decimal import Decimal
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.billing import (
    BillingPayment,
    BillingPaymentMethod,
    Invoice,
    SubscriptionPlan,
    WorkspaceSubscription,
)
from app.models.user import User
from app.services.invoice_service import (
    InvoiceNotFoundError,
    get_workspace_invoice,
    get_workspace_renewal_status,
    list_workspace_invoices,
)
from app.services.payment_service import (
    PaymentConflictError,
    PaymentValidationError,
    list_enabled_payment_methods,
    list_workspace_payments,
    submit_manual_payment,
)
from app.services.subscription_service import (
    PlanNotFoundError,
    calculate_remaining_days,
    ensure_utc,
    get_complimentary_subscription_ids,
    get_current_subscription,
    get_public_plan_by_id,
    get_public_plans,
    get_subscription_grant_type,
    get_subscription_history,
    is_complimentary_subscription,
    is_free_plan,
    select_subscription_plan,
)
from app.services.usage_service import get_workspace_usage_summary

router = APIRouter(prefix="/billing", tags=["billing"])


class SubscriptionSelectRequest(BaseModel):
    """Customer plan selection payload.

    `extra='forbid'` ensures untrusted clients cannot pass workspace_id,
    status, payment approval flags, or price overrides.
    """

    model_config = ConfigDict(extra="forbid")

    plan_id: uuid.UUID


def _format_money(value: Decimal | int | float) -> int | float:
    dec = Decimal(value)
    if dec == dec.to_integral_value():
        return int(dec)
    return float(dec)


def _serialize_plan(plan: SubscriptionPlan) -> dict[str, Any]:
    return {
        "id": str(plan.id),
        "name": plan.name,
        "slug": plan.slug,
        "description": plan.description,
        "monthly_price": _format_money(plan.monthly_price),
        "currency": plan.currency,
        "billing_cycle": "monthly",
        "is_free": is_free_plan(plan),
        "is_active": plan.is_active,
        "is_public": plan.is_public,
        "sort_order": plan.sort_order,
        "limits": dict(plan.limits or {}),
        "features": dict(plan.features or {}),
    }


def _serialize_subscription(
    sub: Optional[WorkspaceSubscription],
    *,
    is_complimentary: bool = False,
) -> Optional[dict[str, Any]]:
    if sub is None:
        return None
    starts_at = ensure_utc(sub.starts_at).isoformat() if sub.starts_at else None
    expires_at = ensure_utc(sub.expires_at).isoformat() if sub.expires_at else None
    cancelled_at = ensure_utc(sub.cancelled_at).isoformat() if sub.cancelled_at else None
    remaining_days = (
        calculate_remaining_days(sub.expires_at) if sub.status == "active" else 0
    )
    grant_type = get_subscription_grant_type(
        sub,
        complimentary_ids={sub.id} if is_complimentary else set(),
    )
    if grant_type in ("complimentary", "free"):
        payment_amount: int | float | None = 0
    elif sub.plan is not None:
        payment_amount = _format_money(sub.plan.monthly_price)
    else:
        payment_amount = None
    return {
        "id": str(sub.id),
        "plan_id": str(sub.plan_id),
        "plan": _serialize_plan(sub.plan) if sub.plan is not None else None,
        "status": sub.status,
        "billing_cycle": sub.billing_cycle,
        "is_complimentary": is_complimentary,
        "grant_type": grant_type,
        "payment_amount": payment_amount,
        "no_expiry": sub.expires_at is None,
        "starts_at": starts_at,
        "expires_at": expires_at,
        "cancelled_at": cancelled_at,
        "remaining_days": remaining_days,
        "created_at": ensure_utc(sub.created_at).isoformat(),
        "updated_at": ensure_utc(sub.updated_at).isoformat(),
    }


@router.get("/plans")
def list_public_plans(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List all active public monthly subscription plans (BDT)."""
    plans = get_public_plans(db)
    return {
        "currency": "BDT",
        "billing_cycle": "monthly",
        "items": [_serialize_plan(p) for p in plans],
    }


@router.get("/plans/{plan_id}")
def get_plan_detail(
    plan_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return details and limits for one active public subscription plan."""
    plan = get_public_plan_by_id(db, plan_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription plan not found.",
        )
    return _serialize_plan(plan)


@router.get("/subscription")
def get_workspace_subscription(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the authenticated workspace's current subscription status."""
    sub = get_current_subscription(db, current_user.workspace_id, expire_if_due=True)
    if sub is None:
        return {
            "has_subscription": False,
            "status": "none",
            "billing_cycle": "monthly",
            "is_complimentary": False,
            "grant_type": "none",
            "payment_amount": None,
            "no_expiry": False,
            "starts_at": None,
            "expires_at": None,
            "remaining_days": None,
            "plan": None,
            "subscription": None,
        }

    is_comp = is_complimentary_subscription(db, sub)
    serialized = _serialize_subscription(sub, is_complimentary=is_comp)
    return {
        "has_subscription": True,
        "status": sub.status,
        "billing_cycle": sub.billing_cycle,
        "is_complimentary": serialized["is_complimentary"],
        "grant_type": serialized["grant_type"],
        "payment_amount": serialized["payment_amount"],
        "no_expiry": serialized["no_expiry"],
        "starts_at": serialized["starts_at"],
        "expires_at": serialized["expires_at"],
        "remaining_days": serialized["remaining_days"],
        "plan": serialized["plan"],
        "subscription": serialized,
    }


@router.post("/subscription/select")
def select_plan(
    payload: SubscriptionSelectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Select a subscription plan for the authenticated workspace.

    - Free plan activates immediately when eligible (never downgrades an active paid plan).
    - Paid plans NEVER activate here; returns a clear `payment_required` response.
    """
    try:
        decision, sub = select_subscription_plan(
            db,
            current_user.workspace_id,
            payload.plan_id,
            actor_id=current_user.id,
        )
    except PlanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=exc.message,
        ) from exc

    return {
        "status": "activated" if decision.action == "activate_free" else decision.action,
        "payment_required": decision.payment_required,
        "message": decision.message,
        "billing_cycle": "monthly",
        "currency": decision.target_plan.currency,
        "amount_due": _format_money(decision.target_plan.monthly_price)
        if decision.payment_required
        else 0,
        "requested_plan": _serialize_plan(decision.target_plan),
        "subscription": _serialize_subscription(sub),
    }


@router.get("/subscription/history")
def list_subscription_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return paginated subscription history strictly for the authenticated workspace."""
    offset = (page - 1) * page_size
    rows, total = get_subscription_history(
        db,
        current_user.workspace_id,
        limit=page_size,
        offset=offset,
    )
    comp_ids = get_complimentary_subscription_ids(db, [r.id for r in rows])
    return {
        "items": [
            _serialize_subscription(r, is_complimentary=(r.id in comp_ids))
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


class ManualPaymentSubmitRequest(BaseModel):
    """Customer manual payment submission payload.

    `extra='forbid'` blocks untrusted fields (workspace_id, amount, status,
    reviewed_by, subscription_status, PIN, OTP, password, card credentials).
    """

    model_config = ConfigDict(extra="forbid")

    plan_id: uuid.UUID
    payment_method: str = Field(min_length=1, max_length=32)
    transaction_id: str = Field(min_length=4, max_length=128)
    sender_reference: Optional[str] = Field(default=None, max_length=128)
    payment_proof_storage_key: Optional[str] = Field(default=None, max_length=255)


def _serialize_customer_payment_method(method: BillingPaymentMethod) -> dict[str, Any]:
    return {
        "method_code": method.method_code,
        "display_name": method.display_name,
        "account_identifier": method.account_identifier,
        "instructions": method.instructions,
        "sort_order": method.sort_order,
    }


def _serialize_customer_payment(payment: BillingPayment) -> dict[str, Any]:
    """Customer-safe payment view (NEVER exposes internal admin_note or reviewed_by)."""
    return {
        "id": str(payment.id),
        "reference": str(payment.id),
        "plan_id": str(payment.plan_id),
        "plan": _serialize_plan(payment.plan) if payment.plan is not None else None,
        "payment_method": payment.payment_method,
        "transaction_id": payment.transaction_id,
        "sender_reference": payment.sender_reference,
        "amount": _format_money(payment.amount),
        "currency": payment.currency,
        "status": payment.status,
        "submitted_at": ensure_utc(payment.submitted_at).isoformat(),
        "reviewed_at": ensure_utc(payment.reviewed_at).isoformat() if payment.reviewed_at else None,
        "rejection_reason": payment.rejection_reason if payment.status == "rejected" else None,
        "has_proof": bool(payment.payment_proof_storage_key),
    }


@router.get("/payment-methods")
def get_enabled_payment_methods(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List only enabled, configured manual payment methods for customers."""
    _ = current_user
    methods = list_enabled_payment_methods(db)
    return {
        "currency": "BDT",
        "proof_upload_supported": False,
        "items": [_serialize_customer_payment_method(m) for m in methods],
    }


@router.post("/payments/submit", status_code=status.HTTP_201_CREATED)
def submit_payment(
    payload: ManualPaymentSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Submit a manual payment for Main Admin verification (remains pending)."""
    try:
        payment = submit_manual_payment(
            db,
            workspace_id=current_user.workspace_id,
            actor_id=current_user.id,
            plan_id=payload.plan_id,
            payment_method=payload.payment_method,
            transaction_id=payload.transaction_id,
            sender_reference=payload.sender_reference,
            payment_proof_storage_key=payload.payment_proof_storage_key,
        )
    except PaymentConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=exc.message,
        ) from exc
    except PaymentValidationError as exc:
        code = status.HTTP_404_NOT_FOUND if exc.code == "plan_not_found" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=exc.message) from exc

    return {
        "status": "pending",
        "message": (
            "Payment submitted and awaiting Main Admin verification. "
            "Your current subscription remains unchanged until approval."
        ),
        "payment_proof_upload_note": (
            "Direct file upload integration is deferred; only validated internal storage keys are accepted."
        ),
        "payment": _serialize_customer_payment(payment),
    }


@router.get("/payments")
def list_my_payments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return paginated payment history strictly for the authenticated workspace."""
    offset = (page - 1) * page_size
    rows, total = list_workspace_payments(
        db,
        current_user.workspace_id,
        limit=page_size,
        offset=offset,
    )
    return {
        "items": [_serialize_customer_payment(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/usage")
def get_my_usage(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real usage vs active plan limits for the authenticated workspace."""
    return get_workspace_usage_summary(db, current_user.workspace_id)


def _serialize_invoice(inv: Invoice) -> dict[str, Any]:
    """Customer-safe immutable invoice snapshot (never exposes internal admin notes or secrets)."""
    return {
        "id": str(inv.id),
        "invoice_number": inv.invoice_number,
        "workspace_name": inv.workspace_name,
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
def list_my_invoices(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return paginated immutable invoices strictly for the authenticated workspace."""
    rows, total = list_workspace_invoices(
        db,
        current_user.workspace_id,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "pdf_supported": False,
        "items": [_serialize_invoice(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/invoices/{invoice_id}")
def get_my_invoice_detail(
    invoice_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return one invoice snapshot owned by the authenticated workspace."""
    try:
        inv = get_workspace_invoice(db, current_user.workspace_id, invoice_id)
    except InvoiceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return _serialize_invoice(inv)


@router.get("/renewal")
def get_my_renewal_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return manual monthly renewal eligibility, pending renewal status, and in-app reminders."""
    return get_workspace_renewal_status(db, current_user.workspace_id)

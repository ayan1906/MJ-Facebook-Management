from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Any, Optional
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models.billing import (
    PAYMENT_METHODS,
    PAYMENT_STATUSES,
    BillingPayment,
    BillingPaymentMethod,
    SubscriptionPlan,
    WorkspaceSubscription,
    normalize_transaction_id,
)
from app.models.user import User
from app.services.audit_service import record_audit_log
from app.services.invoice_service import (
    generate_invoice_for_approved_payment,
    is_subscription_renewal_eligible,
)
from app.services.subscription_service import (
    BillingServiceError,
    PaymentVerificationRequiredError,
    activate_paid_subscription_with_verified_payment,
    add_one_calendar_month,
    ensure_utc,
    expire_due_subscriptions,
    get_active_subscription,
    get_public_plan_by_id,
    is_free_plan,
    record_subscription_event,
)

# Strict safe storage-key format (no URLs, no schemes, no path traversal, no raw file bytes)
_STORAGE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{1,254}$")


class PaymentValidationError(BillingServiceError):
    """Raised when payment input or configuration fails validation."""

    def __init__(self, message: str, *, code: str = "payment_validation_error") -> None:
        super().__init__(message, code=code)


class PaymentNotFoundError(BillingServiceError):
    """Raised when a payment or payment method record does not exist."""

    def __init__(self, message: str = "Payment record not found.") -> None:
        super().__init__(message, code="payment_not_found")


class PaymentConflictError(BillingServiceError):
    """Raised on duplicate transactions, invalid state transitions, or active-plan conflicts."""

    def __init__(self, message: str, *, code: str = "payment_conflict") -> None:
        super().__init__(message, code=code)


def validate_storage_key(raw: Optional[str]) -> Optional[str]:
    """Validate an internal object-storage key without accepting arbitrary external URLs."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    if "://" in cleaned or lower.startswith(("data:", "javascript:", "//")):
        raise PaymentValidationError(
            "External URLs are not allowed for payment proof. Provide a valid internal storage key."
        )
    if ".." in cleaned or "\\" in cleaned or "//" in cleaned or "?" in cleaned or "#" in cleaned:
        raise PaymentValidationError("Payment proof storage key contains invalid path characters.")
    if not _STORAGE_KEY_RE.match(cleaned):
        raise PaymentValidationError("Payment proof storage key format is invalid.")
    return cleaned


def is_payment_method_usable(method: BillingPaymentMethod) -> bool:
    """A payment method is usable only when enabled and fully configured by Main Admin."""
    return (
        bool(method.is_enabled)
        and bool((method.account_identifier or "").strip())
        and bool((method.instructions or "").strip())
    )


def list_enabled_payment_methods(db: Session) -> list[BillingPaymentMethod]:
    """Return only enabled, fully configured manual payment methods for customers."""
    methods = list(
        db.scalars(
            select(BillingPaymentMethod)
            .where(BillingPaymentMethod.is_enabled.is_(True))
            .order_by(BillingPaymentMethod.sort_order.asc(), BillingPaymentMethod.method_code.asc())
        ).all()
    )
    return [m for m in methods if is_payment_method_usable(m)]


def list_all_payment_methods(db: Session) -> list[BillingPaymentMethod]:
    """Return all manual payment methods (enabled and disabled) for Main Admin."""
    return list(
        db.scalars(
            select(BillingPaymentMethod).order_by(
                BillingPaymentMethod.sort_order.asc(),
                BillingPaymentMethod.method_code.asc(),
            )
        ).all()
    )


def submit_manual_payment(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    actor_id: uuid.UUID,
    plan_id: uuid.UUID,
    payment_method: str,
    transaction_id: str,
    sender_reference: Optional[str] = None,
    payment_proof_storage_key: Optional[str] = None,
    now: Optional[datetime] = None,
) -> BillingPayment:
    """Create a pending manual payment submission without activating any subscription."""
    ref_now = now or datetime.now(timezone.utc)

    # 1. Validate active public paid plan
    plan = get_public_plan_by_id(db, plan_id)
    if plan is None:
        raise PaymentValidationError(
            "Selected subscription plan is not available.",
            code="plan_not_found",
        )
    if is_free_plan(plan):
        raise PaymentValidationError(
            "The Free plan does not require payment submission. Select it directly.",
            code="free_plan_no_payment",
        )

    # 2. Validate payment method exists, is enabled, and is configured
    method_code = (payment_method or "").strip().lower()
    if method_code not in PAYMENT_METHODS:
        raise PaymentValidationError("Unsupported payment method.")

    method = db.scalar(
        select(BillingPaymentMethod).where(BillingPaymentMethod.method_code == method_code)
    )
    if method is None or not is_payment_method_usable(method):
        raise PaymentValidationError(
            "Selected payment method is currently disabled or not configured.",
            code="payment_method_unavailable",
        )

    # 3. Normalize transaction ID and validate proof storage key
    norm_txn = normalize_transaction_id(transaction_id)
    if not norm_txn or len(norm_txn) < 4 or len(norm_txn) > 128:
        raise PaymentValidationError(
            "A valid transaction ID (4-128 characters) is required."
        )

    cleaned_sender = (sender_reference or "").strip()[:128] or None
    validated_proof_key = validate_storage_key(payment_proof_storage_key)

    # 4. Duplicate transaction protection across ALL workspaces for this method
    existing_dup = db.scalar(
        select(BillingPayment.id).where(
            BillingPayment.payment_method == method_code,
            BillingPayment.transaction_id == norm_txn,
            BillingPayment.status.in_(("pending", "approved")),
        )
    )
    if existing_dup is not None:
        raise PaymentConflictError(
            "This transaction ID has already been submitted for this payment method.",
            code="duplicate_transaction_id",
        )

    # 5. Server-authoritative amount & currency (never trusted from client)
    server_amount = Decimal(plan.monthly_price)
    payment = BillingPayment(
        workspace_id=workspace_id,
        subscription_id=None,
        plan_id=plan.id,
        payment_method=method_code,
        transaction_id=norm_txn,
        sender_reference=cleaned_sender,
        amount=server_amount,
        currency=plan.currency,
        status="pending",
        submitted_at=ref_now,
        reviewed_at=None,
        reviewed_by=None,
        admin_note=None,
        rejection_reason=None,
        payment_proof_storage_key=validated_proof_key,
    )

    try:
        db.add(payment)
        db.flush()
        record_subscription_event(
            db,
            workspace_id=workspace_id,
            subscription_id=None,
            event_type="payment_submitted",
            previous_status=None,
            new_status="pending",
            actor_id=actor_id,
            metadata={
                "payment_id": str(payment.id),
                "plan_id": str(plan.id),
                "plan_slug": plan.slug,
                "payment_method": method_code,
                "amount": str(server_amount),
                "currency": plan.currency,
                "has_proof_key": bool(validated_proof_key),
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise PaymentConflictError(
            "This transaction ID has already been submitted for this payment method.",
            code="duplicate_transaction_id",
        ) from exc

    loaded = db.scalar(
        select(BillingPayment)
        .options(joinedload(BillingPayment.plan))
        .where(BillingPayment.id == payment.id)
    )
    return loaded or payment


def list_workspace_payments(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[BillingPayment], int]:
    """Return paginated manual payments strictly for one workspace."""
    base_stmt = select(BillingPayment).where(BillingPayment.workspace_id == workspace_id)
    total = db.scalar(select(func.count()).select_from(base_stmt.subquery())) or 0
    rows = list(
        db.scalars(
            base_stmt.options(joinedload(BillingPayment.plan))
            .order_by(BillingPayment.submitted_at.desc(), BillingPayment.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return rows, int(total)


def _load_workspace_primary_users(
    db: Session,
    workspace_ids: set[uuid.UUID],
) -> dict[uuid.UUID, User]:
    if not workspace_ids:
        return {}
    users = list(
        db.scalars(
            select(User)
            .where(User.workspace_id.in_(workspace_ids))
            .order_by(User.created_at.asc())
        ).all()
    )
    by_ws: dict[uuid.UUID, User] = {}
    for u in users:
        existing = by_ws.get(u.workspace_id)
        if existing is None or (existing.role != "customer_admin" and u.role == "customer_admin"):
            by_ws[u.workspace_id] = u
    return by_ws


def list_admin_payments(
    db: Session,
    *,
    status_filter: Optional[str] = None,
    payment_method: Optional[str] = None,
    search_txn: Optional[str] = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Query the Main Admin manual payment review queue with filters and pagination."""
    stmt = select(BillingPayment).options(
        joinedload(BillingPayment.workspace),
        joinedload(BillingPayment.plan),
        joinedload(BillingPayment.reviewer),
    )

    if status_filter and status_filter.lower() != "all":
        st = status_filter.strip().lower()
        if st not in PAYMENT_STATUSES:
            raise PaymentValidationError("Invalid payment status filter.")
        stmt = stmt.where(BillingPayment.status == st)

    if payment_method and payment_method.lower() != "all":
        pm = payment_method.strip().lower()
        if pm not in PAYMENT_METHODS:
            raise PaymentValidationError("Invalid payment method filter.")
        stmt = stmt.where(BillingPayment.payment_method == pm)

    if search_txn and search_txn.strip():
        norm = normalize_transaction_id(search_txn) or search_txn.strip().upper()
        stmt = stmt.where(BillingPayment.transaction_id.ilike(f"%{norm}%"))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(BillingPayment.submitted_at.desc(), BillingPayment.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    customers_by_ws = _load_workspace_primary_users(db, {r.workspace_id for r in rows})
    return [
        {"payment": row, "customer": customers_by_ws.get(row.workspace_id)}
        for row in rows
    ], int(total)


def get_admin_payment_detail(db: Session, payment_id: uuid.UUID) -> dict[str, Any]:
    """Fetch a single payment record with workspace, customer, plan, and reviewer info."""
    payment = db.scalar(
        select(BillingPayment)
        .options(
            joinedload(BillingPayment.workspace),
            joinedload(BillingPayment.plan),
            joinedload(BillingPayment.reviewer),
            joinedload(BillingPayment.subscription),
        )
        .where(BillingPayment.id == payment_id)
    )
    if payment is None:
        raise PaymentNotFoundError()
    customers_by_ws = _load_workspace_primary_users(db, {payment.workspace_id})
    return {"payment": payment, "customer": customers_by_ws.get(payment.workspace_id)}


def approve_payment(
    db: Session,
    *,
    payment_id: uuid.UUID,
    admin_user_id: uuid.UUID,
    admin_note: str,
    now: Optional[datetime] = None,
) -> tuple[BillingPayment, WorkspaceSubscription]:
    """Atomically verify and approve a pending payment, then activate the monthly subscription.

    Uses a conditional UPDATE (WHERE status = 'pending') plus row locking (on PostgreSQL)
    to prevent double approval and race conditions. Refuses to silently overwrite an
    existing active paid subscription.
    """
    cleaned_note = (admin_note or "").strip()
    if not cleaned_note:
        raise PaymentValidationError("An admin confirmation note is required to approve payment.")

    ref_now = now or datetime.now(timezone.utc)

    # Lock row on PostgreSQL to serialize concurrent approval attempts
    payment = db.scalar(
        select(BillingPayment)
        .where(BillingPayment.id == payment_id)
        .with_for_update()
    )
    if payment is None:
        raise PaymentNotFoundError()
    if payment.status != "pending":
        raise PaymentConflictError(
            f"Only pending payments can be approved (current status: {payment.status}).",
            code="payment_not_pending",
        )
    if payment.subscription_id is not None:
        raise PaymentConflictError(
            "This payment is already linked to a subscription and cannot be reused.",
            code="payment_already_used",
        )

    plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.id == payment.plan_id))
    if plan is None or not plan.is_active:
        raise PaymentValidationError("Associated subscription plan is missing or inactive.")
    if is_free_plan(plan):
        raise PaymentValidationError("Cannot approve manual payment for a free plan.")

    if payment.payment_method not in PAYMENT_METHODS:
        raise PaymentValidationError("Payment has an unsupported payment method.")
    if not normalize_transaction_id(payment.transaction_id):
        raise PaymentValidationError("Payment transaction ID is missing or invalid.")
    if Decimal(payment.amount) != Decimal(plan.monthly_price) or payment.currency != plan.currency:
        raise PaymentValidationError(
            "Payment amount or currency does not match the selected plan's monthly price.",
            code="payment_amount_mismatch",
        )

    # Expire any due subscriptions in the same transaction before conflict check
    expire_due_subscriptions(
        db,
        workspace_id=payment.workspace_id,
        now=ref_now,
        actor_id=admin_user_id,
        commit=False,
    )
    # Check active paid subscription: allow seamless non-overlapping SAME-PLAN renewal within 7-day window;
    # block different-plan silent overwrites and premature double renewals!
    existing_active = get_active_subscription(
        db,
        payment.workspace_id,
        expire_if_due=False,
        now=ref_now,
    )
    is_renewal_extension = False
    if existing_active is not None and existing_active.plan is not None and not is_free_plan(existing_active.plan):
        if existing_active.plan_id != plan.id:
            raise PaymentConflictError(
                "Workspace already has an active paid subscription. Resolve or cancel it before approving another payment.",
                code="active_paid_subscription_conflict",
            )
        eligible, _days_left = is_subscription_renewal_eligible(existing_active, now=ref_now)
        if not eligible:
            raise PaymentConflictError(
                "Current subscription is not yet eligible for renewal (renewal opens 7 days before expiry). Prevented double renewal.",
                code="renewal_not_yet_eligible",
            )
        is_renewal_extension = True

    # Atomic conditional state transition (guarantees at-most-one winner across concurrent workers)
    claimed = db.execute(
        update(BillingPayment)
        .where(
            BillingPayment.id == payment.id,
            BillingPayment.status == "pending",
            BillingPayment.subscription_id.is_(None),
        )
        .values(
            status="approved",
            reviewed_at=ref_now,
            reviewed_by=admin_user_id,
            admin_note=cleaned_note,
            updated_at=ref_now,
        )
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise PaymentConflictError(
            "Payment has already been reviewed by another request.",
            code="payment_already_reviewed",
        )

    db.refresh(payment)

    try:
        if is_renewal_extension and existing_active is not None:
            # Extend seamlessly from previous expires_at (no overlapping period, no lost days!)
            period_start = ensure_utc(existing_active.expires_at) if existing_active.expires_at else ref_now
            period_end = add_one_calendar_month(period_start)
            existing_active.expires_at = period_end
            payment.subscription_id = existing_active.id
            sub = existing_active
            db.flush()
            record_subscription_event(
                db,
                workspace_id=payment.workspace_id,
                subscription_id=sub.id,
                event_type="subscription_renewed",
                previous_status="active",
                new_status="active",
                actor_id=admin_user_id,
                metadata={
                    "payment_id": str(payment.id),
                    "plan_id": str(plan.id),
                    "plan_slug": plan.slug,
                    "billing_period_start": period_start.isoformat(),
                    "billing_period_end": period_end.isoformat(),
                },
            )
        else:
            sub = activate_paid_subscription_with_verified_payment(
                db,
                workspace_id=payment.workspace_id,
                plan=plan,
                payment=payment,
                actor_id=admin_user_id,
                now=ref_now,
                commit=False,
                allow_replace_paid=False,
            )
            period_start = ensure_utc(sub.starts_at) if sub.starts_at else ref_now
            period_end = ensure_utc(sub.expires_at) if sub.expires_at else ref_now

        # Generate immutable invoice snapshot ATOMICALLY in the same DB transaction
        generate_invoice_for_approved_payment(
            db,
            payment=payment,
            subscription=sub,
            plan=plan,
            billing_period_start=period_start,
            billing_period_end=period_end,
            issued_at=ref_now,
            commit=False,
        )

        record_subscription_event(
            db,
            workspace_id=payment.workspace_id,
            subscription_id=sub.id,
            event_type="payment_approved",
            previous_status="pending",
            new_status="approved",
            actor_id=admin_user_id,
            metadata={
                "payment_id": str(payment.id),
                "plan_id": str(plan.id),
                "plan_slug": plan.slug,
                "payment_method": payment.payment_method,
                "amount": str(payment.amount),
                "currency": payment.currency,
                "is_renewal": is_renewal_extension,
            },
        )
        record_audit_log(
            db,
            admin_user_id=admin_user_id,
            action_type="approve_renewal_payment" if is_renewal_extension else "approve_billing_payment",
            target_type="billing_payment",
            target_id=str(payment.id),
            result="success",
            metadata={
                "workspace_id": str(payment.workspace_id),
                "subscription_id": str(sub.id),
                "plan_slug": plan.slug,
                "payment_method": payment.payment_method,
                "amount": str(payment.amount),
                "currency": payment.currency,
                "is_renewal": is_renewal_extension,
            },
        )
        db.commit()
    except (BillingServiceError, PaymentVerificationRequiredError) as exc:
        db.rollback()
        raise PaymentConflictError(exc.message, code=exc.code) from exc
    except IntegrityError as exc:
        db.rollback()
        raise PaymentConflictError(
            "Could not activate subscription due to a concurrent update conflict.",
            code="concurrent_activation_conflict",
        ) from exc

    loaded_payment = db.scalar(
        select(BillingPayment)
        .options(
            joinedload(BillingPayment.workspace),
            joinedload(BillingPayment.plan),
            joinedload(BillingPayment.reviewer),
        )
        .where(BillingPayment.id == payment.id)
    )
    loaded_sub = db.scalar(
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.plan))
        .where(WorkspaceSubscription.id == sub.id)
    )
    return loaded_payment or payment, loaded_sub or sub


def reject_payment(
    db: Session,
    *,
    payment_id: uuid.UUID,
    admin_user_id: uuid.UUID,
    rejection_reason: str,
    admin_note: Optional[str] = None,
    now: Optional[datetime] = None,
) -> BillingPayment:
    """Reject a pending payment with a required customer-visible rejection reason."""
    cleaned_reason = (rejection_reason or "").strip()
    if not cleaned_reason:
        raise PaymentValidationError("A rejection reason is required to reject a payment.")

    ref_now = now or datetime.now(timezone.utc)
    cleaned_note = (admin_note or "").strip() or None

    payment = db.scalar(
        select(BillingPayment)
        .where(BillingPayment.id == payment_id)
        .with_for_update()
    )
    if payment is None:
        raise PaymentNotFoundError()
    if payment.status != "pending":
        raise PaymentConflictError(
            f"Only pending payments can be rejected (current status: {payment.status}).",
            code="payment_not_pending",
        )

    claimed = db.execute(
        update(BillingPayment)
        .where(
            BillingPayment.id == payment.id,
            BillingPayment.status == "pending",
        )
        .values(
            status="rejected",
            reviewed_at=ref_now,
            reviewed_by=admin_user_id,
            rejection_reason=cleaned_reason,
            admin_note=cleaned_note,
            updated_at=ref_now,
        )
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise PaymentConflictError(
            "Payment has already been reviewed by another request.",
            code="payment_already_reviewed",
        )

    db.refresh(payment)
    record_subscription_event(
        db,
        workspace_id=payment.workspace_id,
        subscription_id=None,
        event_type="payment_rejected",
        previous_status="pending",
        new_status="rejected",
        actor_id=admin_user_id,
        metadata={
            "payment_id": str(payment.id),
            "plan_id": str(payment.plan_id),
            "payment_method": payment.payment_method,
            "rejection_reason": cleaned_reason,
        },
    )
    record_audit_log(
        db,
        admin_user_id=admin_user_id,
        action_type="reject_billing_payment",
        target_type="billing_payment",
        target_id=str(payment.id),
        result="success",
        metadata={
            "workspace_id": str(payment.workspace_id),
            "payment_method": payment.payment_method,
            "rejection_reason": cleaned_reason,
        },
    )
    db.commit()

    loaded = db.scalar(
        select(BillingPayment)
        .options(
            joinedload(BillingPayment.workspace),
            joinedload(BillingPayment.plan),
            joinedload(BillingPayment.reviewer),
        )
        .where(BillingPayment.id == payment.id)
    )
    return loaded or payment


def update_payment_method(
    db: Session,
    *,
    method_code: str,
    admin_user_id: uuid.UUID,
    display_name: Optional[str] = None,
    account_identifier: Optional[str] = None,
    instructions: Optional[str] = None,
    is_enabled: Optional[bool] = None,
    sort_order: Optional[int] = None,
    provided_fields: set[str],
) -> BillingPaymentMethod:
    """Update a manual payment method configuration (Main Admin only)."""
    code = (method_code or "").strip().lower()
    if code not in PAYMENT_METHODS:
        raise PaymentNotFoundError("Payment method not found.")

    method = db.scalar(
        select(BillingPaymentMethod).where(BillingPaymentMethod.method_code == code)
    )
    if method is None:
        raise PaymentNotFoundError("Payment method not found.")

    if "display_name" in provided_fields and display_name is not None:
        cleaned_name = display_name.strip()
        if not cleaned_name:
            raise PaymentValidationError("Display name cannot be empty.")
        method.display_name = cleaned_name
    if "account_identifier" in provided_fields:
        method.account_identifier = (account_identifier or "").strip() or None
    if "instructions" in provided_fields:
        method.instructions = (instructions or "").strip() or None
    if "sort_order" in provided_fields and sort_order is not None:
        method.sort_order = sort_order

    next_enabled = is_enabled if ("is_enabled" in provided_fields and is_enabled is not None) else method.is_enabled
    if next_enabled:
        if not (method.account_identifier or "").strip():
            raise PaymentValidationError(
                "Configure a valid account identifier before enabling this payment method."
            )
        if not (method.instructions or "").strip():
            raise PaymentValidationError(
                "Configure customer payment instructions before enabling this payment method."
            )
    method.is_enabled = bool(next_enabled)

    record_audit_log(
        db,
        admin_user_id=admin_user_id,
        action_type="update_billing_payment_method",
        target_type="billing_payment_method",
        target_id=method.method_code,
        result="success",
        metadata={
            "method_code": method.method_code,
            "is_enabled": method.is_enabled,
            "has_account_identifier": bool(method.account_identifier),
            "has_instructions": bool(method.instructions),
            "sort_order": method.sort_order,
        },
    )
    db.commit()
    db.refresh(method)
    return method

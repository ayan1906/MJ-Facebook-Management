from datetime import date, datetime, timezone
from decimal import Decimal
import re
from typing import Any, Optional
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.models.billing import (
    BillingPayment,
    Invoice,
    RenewalReminder,
    SubscriptionPlan,
    WorkspaceSubscription,
)
from app.models.user import User
from app.models.workspace import Workspace
from app.services.subscription_service import (
    BillingServiceError,
    ensure_utc,
    get_complimentary_subscription_ids,
    is_free_plan,
)
from app.services.usage_service import current_business_date

RENEWAL_WINDOW_DAYS = 7


class InvoiceNotFoundError(BillingServiceError):
    def __init__(self, message: str = "Invoice not found.") -> None:
        super().__init__(message, code="invoice_not_found")


class InvoiceEligibilityError(BillingServiceError):
    def __init__(
        self,
        message: str = "Invoices can only be generated for verified approved payments.",
    ) -> None:
        super().__init__(message, code="invoice_not_eligible")


def _generate_invoice_number(db: Session, issued_at: datetime, *, attempt: int = 0) -> str:
    """Generate a human-readable, collision-resistant invoice number (never a DB UUID)."""
    ym = ensure_utc(issued_at).strftime("%Y%m")
    prefix = f"MJ-INV-{ym}-"
    existing_count = int(
        db.scalar(
            select(func.count(Invoice.id)).where(Invoice.invoice_number.like(f"{prefix}%"))
        )
        or 0
    )
    seq = existing_count + 1 + attempt
    if attempt >= 3:
        return f"{prefix}{seq:05d}-{uuid.uuid4().hex[:4].upper()}"
    return f"{prefix}{seq:05d}"


def _lookup_workspace_customer(db: Session, workspace_id: uuid.UUID) -> Optional[User]:
    users = list(
        db.scalars(
            select(User)
            .where(User.workspace_id == workspace_id)
            .order_by(User.created_at.asc())
        ).all()
    )
    if not users:
        return None
    for u in users:
        if u.role == "customer_admin":
            return u
    return users[0]


def generate_invoice_for_approved_payment(
    db: Session,
    *,
    payment: BillingPayment,
    subscription: WorkspaceSubscription,
    plan: SubscriptionPlan,
    billing_period_start: Optional[datetime] = None,
    billing_period_end: Optional[datetime] = None,
    issued_at: Optional[datetime] = None,
    commit: bool = False,
) -> Invoice:
    """Idempotently generate an immutable Invoice snapshot for an APPROVED payment.

    - Pending and rejected payments are strictly rejected.
    - At most one Invoice can exist per payment (enforced in code AND DB partial unique index).
    - Safe under concurrent approvals via savepoint retries on invoice_number collisions.
    """
    if payment.status != "approved":
        raise InvoiceEligibilityError()

    existing = db.scalar(select(Invoice).where(Invoice.payment_id == payment.id))
    if existing is not None:
        return existing

    ref_issued = ensure_utc(issued_at) if issued_at is not None else datetime.now(timezone.utc)
    ws = db.scalar(select(Workspace).where(Workspace.id == payment.workspace_id))
    customer = _lookup_workspace_customer(db, payment.workspace_id)
    app_settings = get_settings()
    business_name = (app_settings.app_name or "").strip()[:120] or None

    p_start = ensure_utc(billing_period_start or subscription.starts_at or ref_issued)
    p_end = ensure_utc(billing_period_end or subscription.expires_at or ref_issued)

    invoice: Optional[Invoice] = None
    for attempt in range(6):
        inv_number = _generate_invoice_number(db, ref_issued, attempt=attempt)
        candidate = Invoice(
            workspace_id=payment.workspace_id,
            subscription_id=subscription.id,
            payment_id=payment.id,
            invoice_number=inv_number,
            amount=Decimal(payment.amount),
            currency=payment.currency,
            status="paid",
            issued_at=ref_issued,
            workspace_name=ws.name if ws is not None else None,
            customer_name=customer.full_name if customer is not None else None,
            customer_email=customer.email if customer is not None else None,
            plan_name=plan.name,
            plan_slug=plan.slug,
            payment_method=payment.payment_method,
            transaction_id=payment.transaction_id,
            payment_status="approved",
            billing_period_start=p_start,
            billing_period_end=p_end,
            business_name=business_name,
            invoice_metadata={
                "billing_cycle": "monthly",
                "pdf_supported": False,
                "snapshot_version": 1,
            },
        )
        try:
            with db.begin_nested():
                db.add(candidate)
                db.flush()
            invoice = candidate
            break
        except IntegrityError:
            # Either duplicate payment_id (return existing) or invoice_number collision (retry)
            existing_now = db.scalar(select(Invoice).where(Invoice.payment_id == payment.id))
            if existing_now is not None:
                return existing_now
            continue

    if invoice is None:
        raise BillingServiceError("Unable to generate unique invoice number after retries.")

    if commit:
        db.commit()
        db.refresh(invoice)
    return invoice


def list_workspace_invoices(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Invoice], int]:
    stmt = select(Invoice).where(Invoice.workspace_id == workspace_id)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(Invoice.issued_at.desc(), Invoice.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return rows, total


def get_workspace_invoice(
    db: Session,
    workspace_id: uuid.UUID,
    invoice_id: uuid.UUID,
) -> Invoice:
    inv = db.scalar(
        select(Invoice).where(
            Invoice.id == invoice_id,
            Invoice.workspace_id == workspace_id,
        )
    )
    if inv is None:
        raise InvoiceNotFoundError()
    return inv


def list_admin_invoices(
    db: Session,
    *,
    search: Optional[str] = None,
    workspace_id: Optional[uuid.UUID] = None,
    plan_slug: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Invoice], int]:
    stmt = select(Invoice)
    if search and search.strip():
        cleaned = re.sub(r"\s+", " ", search.strip())
        term = f"%{cleaned}%"
        stmt = stmt.where(
            or_(
                Invoice.invoice_number.ilike(term),
                Invoice.transaction_id.ilike(term),
                Invoice.workspace_name.ilike(term),
            )
        )
    if workspace_id is not None:
        stmt = stmt.where(Invoice.workspace_id == workspace_id)
    if plan_slug and plan_slug.lower() != "all":
        stmt = stmt.where(Invoice.plan_slug == plan_slug.strip().lower())
    if date_from is not None:
        start_dt = datetime(date_from.year, date_from.month, date_from.day, tzinfo=timezone.utc)
        stmt = stmt.where(Invoice.issued_at >= start_dt)
    if date_to is not None:
        end_dt = datetime(date_to.year, date_to.month, date_to.day, 23, 59, 59, tzinfo=timezone.utc)
        stmt = stmt.where(Invoice.issued_at <= end_dt)

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(Invoice.issued_at.desc(), Invoice.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
    )
    return rows, total


def get_admin_invoice_detail(db: Session, invoice_id: uuid.UUID) -> Invoice:
    inv = db.scalar(select(Invoice).where(Invoice.id == invoice_id))
    if inv is None:
        raise InvoiceNotFoundError()
    return inv


# =====================================================================
# RENEWAL ELIGIBILITY & IDEMPOTENT REMINDERS (Asia/Dhaka timezone)
# =====================================================================


def is_subscription_renewal_eligible(
    sub: Optional[WorkspaceSubscription],
    *,
    now: Optional[datetime] = None,
) -> tuple[bool, Optional[int]]:
    """Return (eligible, days_remaining_dhaka) for manual paid renewal.

    Eligible when:
    - Subscription is paid (monthly_price > 0) AND
    - Either already expired OR expires within RENEWAL_WINDOW_DAYS (7 days).
    """
    if sub is None or sub.plan is None or is_free_plan(sub.plan):
        return False, None
    if sub.expires_at is None:
        return False, None

    today = current_business_date(now)
    exp_date = ensure_utc(sub.expires_at).astimezone(
        current_business_date.__globals__["DHAKA_TZ"]
    ).date()
    days_left = (exp_date - today).days

    if sub.status == "expired":
        return True, min(0, days_left)
    if sub.status == "active" and days_left <= RENEWAL_WINDOW_DAYS:
        return True, max(0, days_left)
    return False, max(0, days_left)


def _reminder_stage_for_days_left(days_left: int) -> Optional[str]:
    if days_left <= 0:
        return "on_expiry"
    if days_left <= 1:
        return "1d_before"
    if days_left <= 3:
        return "3d_before"
    if days_left <= 7:
        return "7d_before"
    return None


def queue_due_renewal_reminders(
    db: Session,
    *,
    workspace_id: Optional[uuid.UUID] = None,
    now: Optional[datetime] = None,
    commit: bool = True,
) -> list[RenewalReminder]:
    """Idempotently create in-app renewal reminder records (queued, NOT claimed as sent).

    No external email/SMS/WhatsApp provider is integrated; reminders are surfaced in-app.
    """
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    today = current_business_date(ref_now)

    stmt = (
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.plan))
        .where(
            WorkspaceSubscription.status.in_(("active", "expired")),
            WorkspaceSubscription.expires_at.is_not(None),
        )
    )
    if workspace_id is not None:
        stmt = stmt.where(WorkspaceSubscription.workspace_id == workspace_id)

    subs = list(db.scalars(stmt).all())
    if not subs:
        return []
    comp_ids = get_complimentary_subscription_ids(db, [s.id for s in subs])
    created: list[RenewalReminder] = []

    for sub in subs:
        if sub.plan is None or is_free_plan(sub.plan):
            continue
        if sub.id in comp_ids:
            continue
        eligible, days_left = is_subscription_renewal_eligible(sub, now=ref_now)
        if not eligible or days_left is None:
            continue
        stage = _reminder_stage_for_days_left(days_left)
        if stage is None:
            continue

        exists = db.scalar(
            select(RenewalReminder.id).where(
                RenewalReminder.subscription_id == sub.id,
                RenewalReminder.stage == stage,
            )
        )
        if exists is not None:
            continue

        if stage == "on_expiry":
            msg = f"Your {sub.plan.name} subscription expires today ({today.isoformat()}). Submit a manual renewal payment to keep paid limits."
        else:
            msg = f"Your {sub.plan.name} subscription expires in {days_left} day(s). Submit a manual renewal payment to continue without interruption."

        rem = RenewalReminder(
            workspace_id=sub.workspace_id,
            subscription_id=sub.id,
            stage=stage,
            channel="in_app",
            delivery_status="queued",
            scheduled_for=today,
            message=msg,
        )
        try:
            with db.begin_nested():
                db.add(rem)
                db.flush()
            created.append(rem)
        except IntegrityError:
            # Concurrent reminder creation for the same (subscription_id, stage)
            continue

    if commit and created:
        db.commit()
    return created


def get_workspace_renewal_status(
    db: Session,
    workspace_id: uuid.UUID,
    *,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Return customer-facing renewal eligibility, pending renewal payment, and reminders."""
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    queue_due_renewal_reminders(db, workspace_id=workspace_id, now=ref_now, commit=True)

    sub = db.scalar(
        select(WorkspaceSubscription)
        .options(joinedload(WorkspaceSubscription.plan))
        .where(
            WorkspaceSubscription.workspace_id == workspace_id,
            WorkspaceSubscription.status.in_(("active", "expired")),
        )
        .order_by(WorkspaceSubscription.created_at.desc())
        .limit(1)
    )
    is_comp = bool(sub is not None and sub.id in get_complimentary_subscription_ids(db, [sub.id]))
    eligible, days_left = (False, None) if is_comp else is_subscription_renewal_eligible(sub, now=ref_now)

    pending_payment = None
    if sub is not None and sub.plan is not None:
        pending_payment = db.scalar(
            select(BillingPayment)
            .where(
                BillingPayment.workspace_id == workspace_id,
                BillingPayment.plan_id == sub.plan_id,
                BillingPayment.status == "pending",
            )
            .order_by(BillingPayment.submitted_at.desc())
            .limit(1)
        )

    reminders = list(
        db.scalars(
            select(RenewalReminder)
            .where(RenewalReminder.workspace_id == workspace_id)
            .order_by(RenewalReminder.created_at.desc())
            .limit(10)
        ).all()
    )

    return {
        "timezone": "Asia/Dhaka",
        "eligible_for_renewal": eligible,
        "days_remaining": days_left,
        "current_plan": (
            {
                "id": str(sub.plan.id),
                "slug": sub.plan.slug,
                "name": sub.plan.name,
                "monthly_price": float(sub.plan.monthly_price),
                "currency": sub.plan.currency,
            }
            if sub is not None and sub.plan is not None
            else None
        ),
        "subscription_status": sub.status if sub is not None else "none",
        "expires_at": ensure_utc(sub.expires_at).isoformat() if sub and sub.expires_at else None,
        "has_pending_renewal_payment": pending_payment is not None,
        "pending_payment_id": str(pending_payment.id) if pending_payment is not None else None,
        "reminders": [
            {
                "id": str(r.id),
                "stage": r.stage,
                "channel": r.channel,
                "delivery_status": r.delivery_status,
                "scheduled_for": r.scheduled_for.isoformat(),
                "message": r.message,
                "created_at": ensure_utc(r.created_at).isoformat(),
            }
            for r in reminders
        ],
    }

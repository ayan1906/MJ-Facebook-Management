from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.billing import BillingPaymentMethod, SubscriptionPlan

DEFAULT_PLANS: tuple[dict[str, Any], ...] = (
    {
        "id": uuid.UUID("11111111-1111-4111-8111-000000000001"),
        "slug": "free",
        "name": "Free",
        "description": "Starter monthly plan for testing MJ automation on a single Facebook Page.",
        "monthly_price": Decimal("0.00"),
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
        "id": uuid.UUID("11111111-1111-4111-8111-000000000002"),
        "slug": "pro",
        "name": "Pro",
        "description": "For growing Facebook businesses managing multiple Pages and daily engagement.",
        "monthly_price": Decimal("799.00"),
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
        "id": uuid.UUID("11111111-1111-4111-8111-000000000003"),
        "slug": "ultra",
        "name": "Ultra",
        "description": "High-volume monthly automation for established stores and small teams.",
        "monthly_price": Decimal("1499.00"),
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
        "id": uuid.UUID("11111111-1111-4111-8111-000000000004"),
        "slug": "business",
        "name": "Business",
        "description": "Full-scale monthly plan for agencies and multi-brand teams.",
        "monthly_price": Decimal("2999.00"),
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

DEFAULT_PAYMENT_METHODS: tuple[dict[str, Any], ...] = (
    {
        "id": uuid.UUID("22222222-2222-4222-8222-000000000001"),
        "method_code": "bkash",
        "display_name": "bKash",
        "instructions": None,
        "account_identifier": None,
        "is_enabled": False,
        "sort_order": 1,
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-000000000002"),
        "method_code": "nagad",
        "display_name": "Nagad",
        "instructions": None,
        "account_identifier": None,
        "is_enabled": False,
        "sort_order": 2,
    },
    {
        "id": uuid.UUID("22222222-2222-4222-8222-000000000003"),
        "method_code": "ific_bank",
        "display_name": "IFIC Bank Transfer",
        "instructions": None,
        "account_identifier": None,
        "is_enabled": False,
        "sort_order": 3,
    },
)


def seed_billing_plans(db: Session) -> dict[str, int]:
    """Idempotently seed default monthly BDT plans without overwriting existing rows."""
    created = 0
    skipped = 0

    for spec in DEFAULT_PLANS:
        existing = db.scalar(
            select(SubscriptionPlan).where(SubscriptionPlan.slug == spec["slug"])
        )
        if existing is not None:
            skipped += 1
            continue

        db.add(
            SubscriptionPlan(
                id=spec["id"],
                slug=spec["slug"],
                name=spec["name"],
                description=spec["description"],
                monthly_price=spec["monthly_price"],
                currency=spec["currency"],
                is_active=spec["is_active"],
                is_public=spec["is_public"],
                sort_order=spec["sort_order"],
                limits=dict(spec["limits"]),
                features=dict(spec["features"]),
            )
        )
        created += 1

    db.flush()
    return {"created": created, "skipped": skipped}


def seed_billing_payment_methods(db: Session) -> dict[str, int]:
    """Idempotently seed unconfigured manual payment methods (disabled by default)."""
    created = 0
    skipped = 0

    for spec in DEFAULT_PAYMENT_METHODS:
        existing = db.scalar(
            select(BillingPaymentMethod).where(
                BillingPaymentMethod.method_code == spec["method_code"]
            )
        )
        if existing is not None:
            skipped += 1
            continue

        db.add(
            BillingPaymentMethod(
                id=spec["id"],
                method_code=spec["method_code"],
                display_name=spec["display_name"],
                instructions=spec["instructions"],
                account_identifier=spec["account_identifier"],
                is_enabled=spec["is_enabled"],
                sort_order=spec["sort_order"],
            )
        )
        created += 1

    db.flush()
    return {"created": created, "skipped": skipped}


def seed_billing_defaults(db: Session) -> dict[str, dict[str, int]]:
    """Idempotently seed both plans and unconfigured payment methods."""
    plans_result = seed_billing_plans(db)
    methods_result = seed_billing_payment_methods(db)
    db.commit()
    return {"plans": plans_result, "payment_methods": methods_result}

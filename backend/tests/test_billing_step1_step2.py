from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import (
    BillingPayment,
    BillingPaymentMethod,
    Invoice,
    SubscriptionEvent,
    SubscriptionPlan,
    UsageRecord,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.models.billing import normalize_transaction_id
from app.services.billing_seed import (
    DEFAULT_PAYMENT_METHODS,
    DEFAULT_PLANS,
    seed_billing_defaults,
)
from app.services.subscription_service import (
    PaymentVerificationRequiredError,
    activate_paid_subscription_with_verified_payment,
    add_one_calendar_month,
    assign_free_subscription,
    calculate_monthly_period,
    expire_due_subscriptions,
    is_subscription_expired,
)


@pytest.fixture()
def billing_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with TestingSessionLocal() as db:
        seed_billing_defaults(db)

    def override_get_db():
        db: Session = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    settings = get_settings()
    supabase_url = settings.supabase_url.rstrip("/") or "https://example.supabase.co"
    issuer = f"{supabase_url}/auth/v1"
    monkeypatch.setattr(settings, "supabase_url", supabase_url)
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)
    monkeypatch.setattr(settings, "meta_comment_sync_enabled", False)
    monkeypatch.setattr(settings, "meta_messenger_sync_enabled", False)

    class _FakeSigningKey:
        key = public_key

    class _FakeJWKClient:
        def get_signing_key_from_jwt(self, _token):
            return _FakeSigningKey()

    monkeypatch.setattr("app.core.security._get_jwk_client", lambda _url: _FakeJWKClient())

    def make_token(sub: str, email: str):
        now = datetime.now(timezone.utc)
        return jwt.encode(
            {
                "sub": sub,
                "email": email,
                "aud": "authenticated",
                "iss": issuer,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "billing-test-key"},
        )

    yield TestingSessionLocal, make_token, engine

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


# =====================================================================
# DATABASE MODELS, SEEDS & CONSTRAINTS
# =====================================================================


def test_models_registered_and_metadata_column_mapped(billing_env):
    _SessionLocal, _make_token, engine = billing_env
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())
    expected = {
        "subscription_plans",
        "workspace_subscriptions",
        "billing_payment_methods",
        "billing_payments",
        "usage_records",
        "subscription_events",
        "invoices",
    }
    assert expected.issubset(table_names)

    event_cols = {c["name"] for c in inspector.get_columns("subscription_events")}
    assert "metadata" in event_cols


def test_default_plans_and_limits_seeded_accurately(billing_env):
    SessionLocal, _make_token, _engine = billing_env
    with SessionLocal() as db:
        plans = {p.slug: p for p in db.scalars(select(SubscriptionPlan)).all()}
        assert set(plans.keys()) == {"free", "pro", "ultra", "business"}

        assert plans["free"].monthly_price == Decimal("0.00")
        assert plans["free"].currency == "BDT"
        assert plans["free"].limits == {
            "pages": 1,
            "comments_per_day": 100,
            "messenger_per_day": 50,
            "team_members": 1,
            "scheduled_posts_per_month": 10,
            "automation_rules": 2,
            "reply_history_days": 7,
        }

        assert plans["pro"].monthly_price == Decimal("799.00")
        assert plans["pro"].limits["pages"] == 5
        assert plans["pro"].limits["comments_per_day"] == 1000
        assert plans["pro"].limits["messenger_per_day"] == 500
        assert plans["pro"].limits["team_members"] == 3
        assert plans["pro"].limits["scheduled_posts_per_month"] == 100
        assert plans["pro"].limits["automation_rules"] == 10
        assert plans["pro"].limits["reply_history_days"] == 30

        assert plans["ultra"].monthly_price == Decimal("1499.00")
        assert plans["ultra"].limits["pages"] == 10
        assert plans["ultra"].limits["comments_per_day"] == 3000
        assert plans["ultra"].limits["messenger_per_day"] == 1500
        assert plans["ultra"].limits["team_members"] == 5
        assert plans["ultra"].limits["scheduled_posts_per_month"] == -1
        assert plans["ultra"].limits["automation_rules"] == 30
        assert plans["ultra"].limits["reply_history_days"] == 90

        assert plans["business"].monthly_price == Decimal("2999.00")
        assert plans["business"].limits["pages"] == 25
        assert plans["business"].limits["comments_per_day"] == 10000
        assert plans["business"].limits["messenger_per_day"] == 5000
        assert plans["business"].limits["team_members"] == 15
        assert plans["business"].limits["scheduled_posts_per_month"] == -1
        assert plans["business"].limits["automation_rules"] == 100
        assert plans["business"].limits["reply_history_days"] == 365

        methods = {m.method_code: m for m in db.scalars(select(BillingPaymentMethod)).all()}
        assert set(methods.keys()) == {"bkash", "nagad", "ific_bank"}
        for m in methods.values():
            assert m.account_identifier is None
            assert m.instructions is None
            assert m.is_enabled is False


def test_seed_idempotency_preserves_admin_edits(billing_env):
    SessionLocal, _make_token, _engine = billing_env
    with SessionLocal() as db:
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        pro.monthly_price = Decimal("899.00")
        pro.name = "Pro Custom"

        bkash = db.scalar(
            select(BillingPaymentMethod).where(BillingPaymentMethod.method_code == "bkash")
        )
        bkash.account_identifier = "01700000000-admin-test"
        bkash.is_enabled = True
        db.commit()

        result = seed_billing_defaults(db)
        assert result["plans"] == {"created": 0, "skipped": len(DEFAULT_PLANS)}
        assert result["payment_methods"] == {"created": 0, "skipped": len(DEFAULT_PAYMENT_METHODS)}

        db.refresh(pro)
        db.refresh(bkash)
        assert pro.monthly_price == Decimal("899.00")
        assert pro.name == "Pro Custom"
        assert bkash.account_identifier == "01700000000-admin-test"
        assert bkash.is_enabled is True


def test_constraints_unique_active_txn_usage_and_invoice(billing_env):
    SessionLocal, _make_token, _engine = billing_env
    with SessionLocal() as db:
        ws = Workspace(name="Constraint WS", slug="constraint-ws", status="active")
        db.add(ws)
        db.flush()
        free_plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "free"))

        # 1. Partial unique active subscription per workspace
        db.add(WorkspaceSubscription(workspace_id=ws.id, plan_id=free_plan.id, status="active"))
        db.commit()
        db.add(WorkspaceSubscription(workspace_id=ws.id, plan_id=free_plan.id, status="active"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # 2. Duplicate plan slug blocked
        db.add(SubscriptionPlan(slug="free", name="Dup Free", monthly_price=Decimal("0.00")))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # 3. Duplicate transaction ID per payment method blocked (pending/approved)
        norm_txn = normalize_transaction_id("  ab12  cd34\t")
        assert norm_txn == "AB12 CD34"
        db.add(
            BillingPayment(
                workspace_id=ws.id,
                plan_id=free_plan.id,
                payment_method="bkash",
                transaction_id=norm_txn,
                amount=Decimal("799.00"),
                status="pending",
            )
        )
        db.commit()
        db.add(
            BillingPayment(
                workspace_id=ws.id,
                plan_id=free_plan.id,
                payment_method="bkash",
                transaction_id=normalize_transaction_id("ab12 cd34"),
                amount=Decimal("799.00"),
                status="pending",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Same txn on a different payment method is permitted
        db.add(
            BillingPayment(
                workspace_id=ws.id,
                plan_id=free_plan.id,
                payment_method="nagad",
                transaction_id=norm_txn,
                amount=Decimal("799.00"),
                status="pending",
            )
        )
        db.commit()

        # Rejected txn does not block future retry with same txn id
        rejected_txn = "REJ-999"
        db.add(
            BillingPayment(
                workspace_id=ws.id,
                plan_id=free_plan.id,
                payment_method="bkash",
                transaction_id=rejected_txn,
                amount=Decimal("799.00"),
                status="rejected",
            )
        )
        db.commit()
        db.add(
            BillingPayment(
                workspace_id=ws.id,
                plan_id=free_plan.id,
                payment_method="bkash",
                transaction_id=rejected_txn,
                amount=Decimal("799.00"),
                status="pending",
            )
        )
        db.commit()

        # 4. UsageRecord uniqueness on (workspace_id, metric, usage_date)
        today = date(2026, 12, 26)
        db.add(UsageRecord(workspace_id=ws.id, metric="comments", usage_date=today, quantity=5))
        db.commit()
        db.add(UsageRecord(workspace_id=ws.id, metric="comments", usage_date=today, quantity=8))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # 5. Invoice number uniqueness
        db.add(
            Invoice(
                workspace_id=ws.id,
                invoice_number="INV-2026-0001",
                amount=Decimal("799.00"),
                currency="BDT",
                status="draft",
            )
        )
        db.commit()
        db.add(
            Invoice(
                workspace_id=ws.id,
                invoice_number="INV-2026-0001",
                amount=Decimal("799.00"),
                currency="BDT",
                status="draft",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


# =====================================================================
# SUBSCRIPTION SERVICES
# =====================================================================


def test_monthly_date_calculations_month_end_and_leap_year():
    assert add_one_calendar_month(datetime(2026, 1, 31, 10, 0, tzinfo=timezone.utc)) == datetime(
        2026, 2, 28, 10, 0, tzinfo=timezone.utc
    )
    assert add_one_calendar_month(datetime(2028, 1, 31, 10, 0, tzinfo=timezone.utc)) == datetime(
        2028, 2, 29, 10, 0, tzinfo=timezone.utc
    )
    assert add_one_calendar_month(datetime(2028, 2, 29, 8, 30, tzinfo=timezone.utc)) == datetime(
        2028, 3, 29, 8, 30, tzinfo=timezone.utc
    )
    assert add_one_calendar_month(datetime(2026, 3, 31, 23, 59, tzinfo=timezone.utc)) == datetime(
        2026, 4, 30, 23, 59, tzinfo=timezone.utc
    )
    assert add_one_calendar_month(datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)) == datetime(
        2027, 1, 15, 12, 0, tzinfo=timezone.utc
    )

    start, end = calculate_monthly_period(datetime(2026, 5, 10, 9, 0, tzinfo=timezone.utc))
    assert start.tzinfo is not None
    assert end.tzinfo is not None
    assert end == datetime(2026, 6, 10, 9, 0, tzinfo=timezone.utc)


def test_expiry_service_and_idempotency(billing_env):
    SessionLocal, _make_token, _engine = billing_env
    with SessionLocal() as db:
        ws1 = Workspace(name="Exp 1", slug="exp-1", status="active")
        ws2 = Workspace(name="Exp 2", slug="exp-2", status="active")
        db.add_all([ws1, ws2])
        db.flush()
        free = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "free"))

        past_start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        past_end = datetime(2026, 2, 1, tzinfo=timezone.utc)
        due_sub = WorkspaceSubscription(
            workspace_id=ws1.id,
            plan_id=free.id,
            status="active",
            billing_cycle="monthly",
            starts_at=past_start,
            expires_at=past_end,
        )
        future_sub = WorkspaceSubscription(
            workspace_id=ws2.id,
            plan_id=free.id,
            status="active",
            billing_cycle="monthly",
            starts_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        )
        db.add_all([due_sub, future_sub])
        db.commit()

        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        assert is_subscription_expired(due_sub, now=now) is True
        assert is_subscription_expired(future_sub, now=now) is False

        first = expire_due_subscriptions(db, now=now)
        assert first == [due_sub.id]
        db.refresh(due_sub)
        db.refresh(future_sub)
        assert due_sub.status == "expired"
        assert future_sub.status == "active"

        # Idempotent second run
        second = expire_due_subscriptions(db, now=now)
        assert second == []
        events = db.scalars(
            select(SubscriptionEvent).where(
                SubscriptionEvent.subscription_id == due_sub.id,
                SubscriptionEvent.event_type == "subscription_expired",
            )
        ).all()
        assert len(events) == 1


def test_concurrent_free_activation_protection(billing_env, monkeypatch):
    SessionLocal, _make_token, _engine = billing_env
    with SessionLocal() as db:
        ws = Workspace(name="Race WS", slug="race-ws", status="active")
        db.add(ws)
        db.commit()

        free = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "free"))
        winner = WorkspaceSubscription(
            workspace_id=ws.id,
            plan_id=free.id,
            status="active",
            billing_cycle="monthly",
            starts_at=datetime.now(timezone.utc),
            expires_at=add_one_calendar_month(datetime.now(timezone.utc)),
        )

        # Simulate another transaction committing an active Free sub right before our flush
        real_flush = db.flush
        called = {"once": False}

        def racy_flush(*args, **kwargs):
            if not called["once"]:
                called["once"] = True
                with SessionLocal() as other_db:
                    other_db.add(
                        WorkspaceSubscription(
                            workspace_id=ws.id,
                            plan_id=free.id,
                            status="active",
                            billing_cycle="monthly",
                            starts_at=winner.starts_at,
                            expires_at=winner.expires_at,
                        )
                    )
                    other_db.commit()
            return real_flush(*args, **kwargs)

        monkeypatch.setattr(db, "flush", racy_flush)
        sub, created = assign_free_subscription(db, ws.id)
        assert created is False
        assert sub.status == "active"
        assert sub.workspace_id == ws.id

        all_active = db.scalars(
            select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == ws.id,
                WorkspaceSubscription.status == "active",
            )
        ).all()
        assert len(all_active) == 1


def test_paid_activation_requires_verified_payment(billing_env):
    SessionLocal, _make_token, _engine = billing_env
    with SessionLocal() as db:
        ws = Workspace(name="Pay Guard WS", slug="pay-guard-ws", status="active")
        db.add(ws)
        db.flush()
        admin = User(
            workspace_id=ws.id,
            email="reviewer@mj.example",
            role="super_admin",
            status="active",
            is_active=True,
        )
        db.add(admin)
        db.flush()
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        ultra = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "ultra"))

        # No payment
        with pytest.raises(PaymentVerificationRequiredError):
            activate_paid_subscription_with_verified_payment(
                db, workspace_id=ws.id, plan=pro, payment=None
            )

        # Pending payment
        pending_pay = BillingPayment(
            workspace_id=ws.id,
            plan_id=pro.id,
            payment_method="bkash",
            transaction_id="PENDING-1",
            amount=Decimal("799.00"),
            status="pending",
        )
        db.add(pending_pay)
        db.commit()
        with pytest.raises(PaymentVerificationRequiredError):
            activate_paid_subscription_with_verified_payment(
                db, workspace_id=ws.id, plan=pro, payment=pending_pay
            )

        # Underpaid approved payment
        underpaid = BillingPayment(
            workspace_id=ws.id,
            plan_id=pro.id,
            payment_method="nagad",
            transaction_id="UNDER-1",
            amount=Decimal("100.00"),
            status="approved",
            reviewed_at=datetime.now(timezone.utc),
            reviewed_by=admin.id,
        )
        db.add(underpaid)
        db.commit()
        with pytest.raises(PaymentVerificationRequiredError):
            activate_paid_subscription_with_verified_payment(
                db, workspace_id=ws.id, plan=pro, payment=underpaid
            )

        # Plan mismatch
        valid_pro_pay = BillingPayment(
            workspace_id=ws.id,
            plan_id=pro.id,
            payment_method="bkash",
            transaction_id="VALID-PRO-1",
            amount=Decimal("799.00"),
            status="approved",
            reviewed_at=datetime.now(timezone.utc),
            reviewed_by=admin.id,
        )
        db.add(valid_pro_pay)
        db.commit()
        with pytest.raises(PaymentVerificationRequiredError):
            activate_paid_subscription_with_verified_payment(
                db, workspace_id=ws.id, plan=ultra, payment=valid_pro_pay
            )

        # Valid approved payment activates Pro monthly subscription
        activated = activate_paid_subscription_with_verified_payment(
            db, workspace_id=ws.id, plan=pro, payment=valid_pro_pay, actor_id=admin.id
        )
        assert activated.status == "active"
        assert activated.plan_id == pro.id
        assert activated.billing_cycle == "monthly"
        db.refresh(valid_pro_pay)
        assert valid_pro_pay.subscription_id == activated.id


# =====================================================================
# SUBSCRIPTION API ENDPOINTS & WORKSPACE ISOLATION
# =====================================================================


def test_public_plans_and_unauthorized_rejection(billing_env):
    SessionLocal, _make_token, _engine = billing_env
    client = TestClient(app)

    # Add a hidden/non-public plan to confirm it is excluded
    with SessionLocal() as db:
        hidden = SubscriptionPlan(
            slug="enterprise-hidden",
            name="Hidden",
            monthly_price=Decimal("9999.00"),
            is_active=True,
            is_public=False,
        )
        db.add(hidden)
        db.commit()
        hidden_id = hidden.id

    r_plans = client.get("/api/v1/billing/plans")
    assert r_plans.status_code == 200
    body = r_plans.json()
    assert body["currency"] == "BDT"
    assert body["billing_cycle"] == "monthly"
    slugs = [p["slug"] for p in body["items"]]
    assert slugs == ["free", "pro", "ultra", "business"]

    pro_id = next(p["id"] for p in body["items"] if p["slug"] == "pro")
    r_detail = client.get(f"/api/v1/billing/plans/{pro_id}")
    assert r_detail.status_code == 200
    assert r_detail.json()["monthly_price"] == 799
    assert r_detail.json()["limits"]["pages"] == 5

    assert client.get(f"/api/v1/billing/plans/{hidden_id}").status_code == 404
    assert client.get(f"/api/v1/billing/plans/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/v1/billing/plans/not-a-uuid").status_code == 422

    # Protected routes reject unauthenticated calls
    assert client.get("/api/v1/billing/subscription").status_code == 401
    assert client.post("/api/v1/billing/subscription/select", json={"plan_id": pro_id}).status_code == 401
    assert client.get("/api/v1/billing/subscription/history").status_code == 401


def test_subscription_flow_paid_guard_downgrade_and_isolation(billing_env):
    SessionLocal, make_token, _engine = billing_env
    client = TestClient(app)

    headers_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ws_a@mj.example')}"}
    headers_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ws_b@mj.example')}"}

    me_a = client.get("/api/v1/auth/me", headers=headers_a)
    me_b = client.get("/api/v1/auth/me", headers=headers_b)
    assert me_a.status_code == 200 and me_b.status_code == 200
    ws_a_id = uuid.UUID(me_a.json()["workspace"]["id"])
    ws_b_id = uuid.UUID(me_b.json()["workspace"]["id"])

    plans = {p["slug"]: p for p in client.get("/api/v1/billing/plans").json()["items"]}
    free_id = plans["free"]["id"]
    pro_id = plans["pro"]["id"]

    # Initially no subscription
    s0 = client.get("/api/v1/billing/subscription", headers=headers_a)
    assert s0.status_code == 200
    assert s0.json()["has_subscription"] is False
    assert s0.json()["status"] == "none"

    # Untrusted extra fields rejected (cannot spoof workspace_id / status / approved)
    spoof = client.post(
        "/api/v1/billing/subscription/select",
        json={"plan_id": pro_id, "workspace_id": str(ws_b_id), "status": "active"},
        headers=headers_a,
    )
    assert spoof.status_code == 422

    # Free plan activates immediately
    sel_free = client.post(
        "/api/v1/billing/subscription/select",
        json={"plan_id": free_id},
        headers=headers_a,
    )
    assert sel_free.status_code == 200
    assert sel_free.json()["status"] == "activated"
    assert sel_free.json()["payment_required"] is False
    assert sel_free.json()["subscription"]["plan"]["slug"] == "free"
    assert sel_free.json()["subscription"]["status"] == "active"
    assert sel_free.json()["subscription"]["remaining_days"] >= 28

    # Selecting Free again is idempotent
    sel_free_again = client.post(
        "/api/v1/billing/subscription/select",
        json={"plan_id": free_id},
        headers=headers_a,
    )
    assert sel_free_again.status_code == 200
    assert sel_free_again.json()["status"] == "already_active"

    # Selecting Pro MUST NOT activate Pro and MUST NOT create fake payments
    sel_pro = client.post(
        "/api/v1/billing/subscription/select",
        json={"plan_id": pro_id},
        headers=headers_a,
    )
    assert sel_pro.status_code == 200
    assert sel_pro.json()["status"] == "payment_required"
    assert sel_pro.json()["payment_required"] is True
    assert sel_pro.json()["amount_due"] == 799
    assert sel_pro.json()["currency"] == "BDT"
    # Existing Free subscription preserved
    assert sel_pro.json()["subscription"]["plan"]["slug"] == "free"
    assert sel_pro.json()["subscription"]["status"] == "active"

    with SessionLocal() as db:
        assert db.scalars(select(BillingPayment)).all() == []

    # Invalid/missing plan ID
    assert (
        client.post(
            "/api/v1/billing/subscription/select",
            json={"plan_id": str(uuid.uuid4())},
            headers=headers_a,
        ).status_code
        == 404
    )

    # Active paid -> Free downgrade is deferred (simulate verified paid sub for workspace B)
    with SessionLocal() as db:
        pro_plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        now = datetime.now(timezone.utc)
        db.add(
            WorkspaceSubscription(
                workspace_id=ws_b_id,
                plan_id=pro_plan.id,
                status="active",
                billing_cycle="monthly",
                starts_at=now,
                expires_at=add_one_calendar_month(now),
            )
        )
        db.commit()

    downgrade = client.post(
        "/api/v1/billing/subscription/select",
        json={"plan_id": free_id},
        headers=headers_b,
    )
    assert downgrade.status_code == 200
    assert downgrade.json()["status"] == "downgrade_deferred"
    assert downgrade.json()["subscription"]["plan"]["slug"] == "pro"
    assert downgrade.json()["subscription"]["status"] == "active"

    # Workspace history isolation
    hist_a = client.get("/api/v1/billing/subscription/history", headers=headers_a).json()
    hist_b = client.get("/api/v1/billing/subscription/history", headers=headers_b).json()
    assert hist_a["total"] == 1
    assert hist_a["items"][0]["plan"]["slug"] == "free"
    assert hist_b["total"] == 1
    assert hist_b["items"][0]["plan"]["slug"] == "pro"
    assert hist_a["items"][0]["id"] != hist_b["items"][0]["id"]

    # Customer cannot hit Super Admin billing endpoints
    assert client.get("/api/v1/admin/plans", headers=headers_a).status_code == 403
    assert client.get("/api/v1/admin/subscriptions", headers=headers_a).status_code == 403
    assert (
        client.patch(
            f"/api/v1/admin/plans/{pro_id}",
            json={"monthly_price_cents": 0},
            headers=headers_a,
        ).status_code
        == 403
    )

    # Confirm workspace A never had a paid active sub
    with SessionLocal() as db:
        a_active = db.scalar(
            select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == ws_a_id,
                WorkspaceSubscription.status == "active",
            )
        )
        assert a_active is not None
        assert a_active.plan_id == uuid.UUID(free_id)

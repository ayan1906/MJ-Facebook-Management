from datetime import datetime, timedelta, timezone
from decimal import Decimal
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import (
    BillingPayment,
    Invoice,
    RenewalReminder,
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults
from app.services.invoice_service import (
    InvoiceEligibilityError,
    generate_invoice_for_approved_payment,
    queue_due_renewal_reminders,
)
from app.services.payment_service import PaymentConflictError, approve_payment
from app.services.subscription_service import add_one_calendar_month


@pytest.fixture()
def step78_env(monkeypatch):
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
            headers={"kid": "step78-key"},
        )

    def seed_admin():
        admin_sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            ws = Workspace(name="MJ Admin HQ", slug=f"adm-{uuid.uuid4().hex[:6]}", status="active")
            db.add(ws)
            db.flush()
            u = User(
                workspace_id=ws.id,
                supabase_user_id=admin_sub,
                email="superadmin@mj.example",
                full_name="Main Admin",
                role="super_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            db.commit()
            return u.id, {"Authorization": f"Bearer {make_token(str(admin_sub), 'superadmin@mj.example')}"}

    yield TestingSessionLocal, make_token, seed_admin

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_invoice_generation_idempotency_snapshot_and_isolation(step78_env):
    SessionLocal, make_token, seed_admin = step78_env
    client = TestClient(app)
    _admin_id, admin_headers = seed_admin()

    # Enable bKash with test placeholder
    assert (
        client.patch(
            "/api/v1/admin/billing/payment-methods/bkash",
            json={
                "account_identifier": "TEST-BKASH-INV",
                "instructions": "Test instructions",
                "is_enabled": True,
            },
            headers=admin_headers,
        ).status_code
        == 200
    )

    headers_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'inv_a@mj.example')}"}
    headers_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'inv_b@mj.example')}"}
    client.get("/api/v1/auth/me", headers=headers_a)
    client.get("/api/v1/auth/me", headers=headers_b)

    plans = {p["slug"]: p for p in client.get("/api/v1/billing/plans").json()["items"]}
    pro_id = plans["pro"]["id"]

    # Submit pending payment -> MUST NOT create an invoice
    sub_res = client.post(
        "/api/v1/billing/payments/submit",
        json={"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "INV-TEST-001"},
        headers=headers_a,
    )
    assert sub_res.status_code == 201
    pay_id = sub_res.json()["payment"]["id"]

    assert client.get("/api/v1/billing/invoices", headers=headers_a).json()["total"] == 0

    with SessionLocal() as db:
        pay = db.scalar(select(BillingPayment).where(BillingPayment.id == uuid.UUID(pay_id)))
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        ws_sub = WorkspaceSubscription(workspace_id=pay.workspace_id, plan_id=pro.id, status="pending")
        with pytest.raises(InvoiceEligibilityError):
            generate_invoice_for_approved_payment(db, payment=pay, subscription=ws_sub, plan=pro)

    # Approve payment -> atomically generates ONE immutable invoice
    app_res = client.post(
        f"/api/v1/admin/billing/payments/{pay_id}/approve",
        json={"admin_note": "Verified for invoice test"},
        headers=admin_headers,
    )
    assert app_res.status_code == 200

    invs_a = client.get("/api/v1/billing/invoices", headers=headers_a).json()
    assert invs_a["total"] == 1
    inv = invs_a["items"][0]
    assert inv["invoice_number"].startswith("MJ-INV-")
    assert inv["invoice_number"] != inv["id"]  # Never DB UUID
    assert inv["amount"] == 799
    assert inv["plan_name"] == "Pro"
    assert inv["customer_email"] == "inv_a@mj.example"
    assert inv["pdf_supported"] is False
    assert "admin_note" not in inv

    # Mutate plan price after approval -> historical invoice MUST stay 799!
    with SessionLocal() as db:
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        pro.monthly_price = Decimal("999.00")
        pro.name = "Pro Renamed"
        db.commit()

        # Idempotent call returns the exact same invoice
        pay = db.scalar(select(BillingPayment).where(BillingPayment.id == uuid.UUID(pay_id)))
        sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.id == pay.subscription_id))
        same_inv = generate_invoice_for_approved_payment(db, payment=pay, subscription=sub, plan=pro)
        assert same_inv.invoice_number == inv["invoice_number"]
        assert same_inv.amount == Decimal("799.00")
        assert same_inv.plan_name == "Pro"

    # Cross-workspace isolation & RBAC
    assert client.get(f"/api/v1/billing/invoices/{inv['id']}", headers=headers_b).status_code == 404
    assert client.get("/api/v1/billing/invoices", headers=headers_b).json()["total"] == 0
    assert client.get("/api/v1/admin/billing/invoices", headers=headers_a).status_code == 403

    # Main Admin can search by invoice_number & transaction_id
    adm_inv = client.get(
        "/api/v1/admin/billing/invoices",
        params={"search": "INV-TEST-001"},
        headers=admin_headers,
    )
    assert adm_inv.status_code == 200
    assert adm_inv.json()["total"] == 1
    assert adm_inv.json()["items"][0]["invoice_number"] == inv["invoice_number"]


def test_renewal_reminders_idempotent_seamless_extension_and_double_renewal_guard(step78_env):
    SessionLocal, make_token, seed_admin = step78_env
    client = TestClient(app)
    admin_id, admin_headers = seed_admin()

    client.patch(
        "/api/v1/admin/billing/payment-methods/bkash",
        json={
            "account_identifier": "TEST-BKASH-REN",
            "instructions": "Send exact renewal amount.",
            "is_enabled": True,
        },
        headers=admin_headers,
    )

    cust_headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ren@mj.example')}"}
    me = client.get("/api/v1/auth/me", headers=cust_headers).json()
    ws_id = uuid.UUID(me["workspace"]["id"])

    plans = {p["slug"]: p for p in client.get("/api/v1/billing/plans").json()["items"]}
    pro_id = plans["pro"]["id"]

    now = datetime.now(timezone.utc)
    # Active Pro sub expiring in 20 days -> NOT yet eligible for renewal (prevents double renewal!)
    with SessionLocal() as db:
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        sub = WorkspaceSubscription(
            workspace_id=ws_id,
            plan_id=pro.id,
            status="active",
            billing_cycle="monthly",
            starts_at=now - timedelta(days=10),
            expires_at=now + timedelta(days=20),
        )
        db.add(sub)
        db.commit()
        sub_id = sub.id

    r_early = client.get("/api/v1/billing/renewal", headers=cust_headers).json()
    assert r_early["eligible_for_renewal"] is False

    early_pay = client.post(
        "/api/v1/billing/payments/submit",
        json={"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "EARLY-REN-1"},
        headers=cust_headers,
    ).json()["payment"]

    # Approving early renewal must return 409 (prevents double renewal!)
    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{early_pay['id']}/approve",
            json={"admin_note": "Too early"},
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Move expiry to 3 days from now -> eligible + queues '3d_before' reminder ONCE!
    old_expiry = now + timedelta(days=3)
    with SessionLocal() as db:
        sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.id == sub_id))
        sub.expires_at = old_expiry
        db.commit()

        created_1 = queue_due_renewal_reminders(db, workspace_id=ws_id, now=now)
        created_2 = queue_due_renewal_reminders(db, workspace_id=ws_id, now=now)
        assert len(created_1) == 1
        assert created_1[0].stage == "3d_before"
        assert created_1[0].delivery_status == "queued"
        assert len(created_2) == 0  # Strictly idempotent!

    r_due = client.get("/api/v1/billing/renewal", headers=cust_headers).json()
    assert r_due["eligible_for_renewal"] is True
    assert r_due["has_pending_renewal_payment"] is True
    assert len(r_due["reminders"]) == 1
    assert r_due["reminders"][0]["delivery_status"] == "queued"

    # Approve renewal payment -> extends seamlessly from old_expiry (NO overlapping period!) + issues invoice
    approve_res = client.post(
        f"/api/v1/admin/billing/payments/{early_pay['id']}/approve",
        json={"admin_note": "Verified renewal payment"},
        headers=admin_headers,
    )
    assert approve_res.status_code == 200
    expected_new_end = add_one_calendar_month(old_expiry)

    with SessionLocal() as db:
        refreshed_sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.id == sub_id))
        assert abs((refreshed_sub.expires_at.replace(tzinfo=timezone.utc) - expected_new_end).total_seconds()) < 2
        invs = db.scalars(select(Invoice).where(Invoice.workspace_id == ws_id)).all()
        assert len(invs) == 1
        assert abs((invs[0].billing_period_start.replace(tzinfo=timezone.utc) - old_expiry).total_seconds()) < 2
        assert abs((invs[0].billing_period_end.replace(tzinfo=timezone.utc) - expected_new_end).total_seconds()) < 2
        # Confirm no secrets leak in invoice JSON
        assert "secret" not in str(invs[0].invoice_metadata).lower()
        assert db.scalars(select(RenewalReminder).where(RenewalReminder.subscription_id == sub_id)).all()

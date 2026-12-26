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
    AdminAuditLog,
    BillingPayment,
    BillingPaymentMethod,
    SubscriptionEvent,
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults
from app.services.payment_service import (
    PaymentConflictError,
    PaymentValidationError,
    approve_payment,
    validate_storage_key,
)
from app.services.subscription_service import add_one_calendar_month


@pytest.fixture()
def billing_admin_env(monkeypatch):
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
            headers={"kid": "billing-s34-key"},
        )

    def seed_super_admin():
        admin_sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            admin_ws = Workspace(name="MJ Platform Admin", slug=f"admin-{uuid.uuid4().hex[:6]}", status="active")
            db.add(admin_ws)
            db.flush()
            admin = User(
                workspace_id=admin_ws.id,
                supabase_user_id=admin_sub,
                email="mainadmin@mj.example",
                full_name="Main Admin",
                role="super_admin",
                status="active",
                is_active=True,
            )
            db.add(admin)
            db.commit()
            admin_id = admin.id
        return admin_id, {"Authorization": f"Bearer {make_token(str(admin_sub), 'mainadmin@mj.example')}"}

    yield TestingSessionLocal, make_token, seed_super_admin

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_storage_key_validation():
    assert validate_storage_key(None) is None
    assert validate_storage_key("   ") is None
    assert validate_storage_key("billing/proofs/2026/ws1/receipt.png") == "billing/proofs/2026/ws1/receipt.png"

    for bad in (
        "https://evil.example/proof.png",
        "http://example.com/a.jpg",
        "data:image/png;base64,abc",
        "javascript:alert(1)",
        "//cdn.example.com/x.png",
        "../secret/file.png",
        "billing\\windows\\path.png",
        "billing/a?token=123",
    ):
        with pytest.raises(PaymentValidationError):
            validate_storage_key(bad)


def test_payment_method_config_auth_and_enable_guard(billing_admin_env):
    _SessionLocal, make_token, seed_super_admin = billing_admin_env
    client = TestClient(app)
    _admin_id, admin_headers = seed_super_admin()
    cust_headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'cust@mj.example')}"}
    client.get("/api/v1/auth/me", headers=cust_headers)

    # Initially all 3 seeded methods are disabled and NOT exposed to customers
    cust_methods = client.get("/api/v1/billing/payment-methods", headers=cust_headers)
    assert cust_methods.status_code == 200
    assert cust_methods.json()["items"] == []
    assert cust_methods.json()["proof_upload_supported"] is False

    # Customer forbidden from admin payment-method endpoints
    assert client.get("/api/v1/admin/billing/payment-methods", headers=cust_headers).status_code == 403
    assert (
        client.patch(
            "/api/v1/admin/billing/payment-methods/bkash",
            json={"is_enabled": True},
            headers=cust_headers,
        ).status_code
        == 403
    )

    # Main Admin sees all 3 unconfigured methods
    adm_methods = client.get("/api/v1/admin/billing/payment-methods", headers=admin_headers)
    assert adm_methods.status_code == 200
    codes = [m["method_code"] for m in adm_methods.json()["items"]]
    assert codes == ["bkash", "nagad", "ific_bank"]

    # Main Admin CANNOT enable without account_identifier & instructions
    bad_enable = client.patch(
        "/api/v1/admin/billing/payment-methods/bkash",
        json={"is_enabled": True},
        headers=admin_headers,
    )
    assert bad_enable.status_code == 400

    # Configure and enable bKash with test placeholder (never real account)
    good_enable = client.patch(
        "/api/v1/admin/billing/payment-methods/bkash",
        json={
            "account_identifier": "TEST-MERCHANT-PLACEHOLDER",
            "instructions": "Send exact monthly BDT amount and submit TrxID.",
            "is_enabled": True,
        },
        headers=admin_headers,
    )
    assert good_enable.status_code == 200
    assert good_enable.json()["is_enabled"] is True
    assert good_enable.json()["is_configured"] is True

    # Customer now sees ONLY bKash (nagad & ific_bank stay hidden)
    cust_after = client.get("/api/v1/billing/payment-methods", headers=cust_headers)
    assert cust_after.status_code == 200
    assert [m["method_code"] for m in cust_after.json()["items"]] == ["bkash"]


def test_submission_validation_duplicates_isolation_and_spoof_guards(billing_admin_env):
    SessionLocal, make_token, seed_super_admin = billing_admin_env
    client = TestClient(app)
    _admin_id, admin_headers = seed_super_admin()

    # Enable bKash for testing
    assert (
        client.patch(
            "/api/v1/admin/billing/payment-methods/bkash",
            json={
                "account_identifier": "TEST-BKASH-ACCOUNT",
                "instructions": "Use Send Money with exact amount.",
                "is_enabled": True,
            },
            headers=admin_headers,
        ).status_code
        == 200
    )

    headers_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'alpha@mj.example')}"}
    headers_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'beta@mj.example')}"}
    me_a = client.get("/api/v1/auth/me", headers=headers_a).json()
    me_b = client.get("/api/v1/auth/me", headers=headers_b).json()
    ws_a_id = uuid.UUID(me_a["workspace"]["id"])
    ws_b_id = uuid.UUID(me_b["workspace"]["id"])

    plans = {p["slug"]: p for p in client.get("/api/v1/billing/plans").json()["items"]}
    free_id = plans["free"]["id"]
    pro_id = plans["pro"]["id"]

    # Activate Free for WS A first (must be preserved during pending payment submission)
    assert (
        client.post(
            "/api/v1/billing/subscription/select",
            json={"plan_id": free_id},
            headers=headers_a,
        ).status_code
        == 200
    )

    # Reject disabled method (nagad)
    assert (
        client.post(
            "/api/v1/billing/payments/submit",
            json={
                "plan_id": pro_id,
                "payment_method": "nagad",
                "transaction_id": "NAGAD12345",
            },
            headers=headers_a,
        ).status_code
        == 400
    )

    # Reject Free plan payment & missing plan
    assert (
        client.post(
            "/api/v1/billing/payments/submit",
            json={
                "plan_id": free_id,
                "payment_method": "bkash",
                "transaction_id": "FREE12345",
            },
            headers=headers_a,
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/billing/payments/submit",
            json={
                "plan_id": str(uuid.uuid4()),
                "payment_method": "bkash",
                "transaction_id": "MISSING123",
            },
            headers=headers_a,
        ).status_code
        == 404
    )

    # Reject untrusted fields (status, amount, workspace_id, pin, otp, reviewed_by)
    for spoof_payload in (
        {"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "SPOOF1", "status": "approved"},
        {"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "SPOOF2", "amount": 1},
        {"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "SPOOF3", "workspace_id": str(ws_b_id)},
        {"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "SPOOF4", "pin": "1234"},
        {"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "SPOOF5", "otp": "5678"},
    ):
        assert (
            client.post("/api/v1/billing/payments/submit", json=spoof_payload, headers=headers_a).status_code
            == 422
        )

    # Reject external proof URL
    assert (
        client.post(
            "/api/v1/billing/payments/submit",
            json={
                "plan_id": pro_id,
                "payment_method": "bkash",
                "transaction_id": "URLPROOF1",
                "payment_proof_storage_key": "https://evil.example/a.png",
            },
            headers=headers_a,
        ).status_code
        == 400
    )

    # Valid submission by WS A
    ok = client.post(
        "/api/v1/billing/payments/submit",
        json={
            "plan_id": pro_id,
            "payment_method": "bkash",
            "transaction_id": "  trx  ab9900  ",
            "sender_reference": "017XXXXXXXX",
            "payment_proof_storage_key": "billing/proofs/2026/alpha/rec1.png",
        },
        headers=headers_a,
    )
    assert ok.status_code == 201
    pay = ok.json()["payment"]
    assert pay["status"] == "pending"
    assert pay["amount"] == 799
    assert pay["currency"] == "BDT"
    assert pay["transaction_id"] == "TRX AB9900"
    assert pay["has_proof"] is True
    assert "admin_note" not in pay
    assert "reviewed_by" not in pay

    # Existing Free subscription MUST stay active (not upgraded!)
    sub_a = client.get("/api/v1/billing/subscription", headers=headers_a).json()
    assert sub_a["status"] == "active"
    assert sub_a["plan"]["slug"] == "free"

    # Duplicate transaction ID rejected across DIFFERENT workspace (case/space normalized)
    dup = client.post(
        "/api/v1/billing/payments/submit",
        json={
            "plan_id": pro_id,
            "payment_method": "bkash",
            "transaction_id": "trx ab9900",
        },
        headers=headers_b,
    )
    assert dup.status_code == 409

    # Payment history isolation: WS B sees 0 payments, WS A sees 1
    assert client.get("/api/v1/billing/payments", headers=headers_b).json()["total"] == 0
    hist_a = client.get("/api/v1/billing/payments", headers=headers_a).json()
    assert hist_a["total"] == 1
    assert hist_a["items"][0]["id"] == pay["id"]
    assert "admin_note" not in hist_a["items"][0]

    # Customer forbidden from ALL admin billing endpoints
    assert client.get("/api/v1/admin/billing/payments", headers=headers_a).status_code == 403
    assert client.get(f"/api/v1/admin/billing/payments/{pay['id']}", headers=headers_a).status_code == 403
    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{pay['id']}/approve",
            json={"admin_note": "self approve"},
            headers=headers_a,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{pay['id']}/reject",
            json={"rejection_reason": "nope"},
            headers=headers_a,
        ).status_code
        == 403
    )

    with SessionLocal() as db:
        assert db.scalar(
            select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == ws_a_id,
                WorkspaceSubscription.status == "active",
            )
        ).plan.slug == "free"


def test_admin_queue_approve_reject_conflicts_and_concurrency(billing_admin_env, monkeypatch):
    SessionLocal, make_token, seed_super_admin = billing_admin_env
    client = TestClient(app)
    admin_id, admin_headers = seed_super_admin()

    client.patch(
        "/api/v1/admin/billing/payment-methods/bkash",
        json={
            "account_identifier": "TEST-BKASH-ACCOUNT",
            "instructions": "Send Money to test placeholder.",
            "is_enabled": True,
        },
        headers=admin_headers,
    )

    headers_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'pay_a@mj.example')}"}
    headers_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'pay_b@mj.example')}"}
    ws_a_id = uuid.UUID(client.get("/api/v1/auth/me", headers=headers_a).json()["workspace"]["id"])
    ws_b_id = uuid.UUID(client.get("/api/v1/auth/me", headers=headers_b).json()["workspace"]["id"])

    plans = {p["slug"]: p for p in client.get("/api/v1/billing/plans").json()["items"]}
    free_id = plans["free"]["id"]
    pro_id = plans["pro"]["id"]
    ultra_id = plans["ultra"]["id"]

    # WS A activates Free then submits Pro payment
    client.post("/api/v1/billing/subscription/select", json={"plan_id": free_id}, headers=headers_a)
    p1 = client.post(
        "/api/v1/billing/payments/submit",
        json={"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "APPROVE-ME-1"},
        headers=headers_a,
    ).json()["payment"]

    # Main Admin queue filters & detail
    q_all = client.get(
        "/api/v1/admin/billing/payments",
        params={"status": "pending", "payment_method": "bkash", "search": "approve-me"},
        headers=admin_headers,
    )
    assert q_all.status_code == 200
    assert q_all.json()["total"] == 1
    assert q_all.json()["items"][0]["customer"]["email"] == "pay_a@mj.example"

    detail = client.get(f"/api/v1/admin/billing/payments/{p1['id']}", headers=admin_headers)
    assert detail.status_code == 200
    assert detail.json()["transaction_id"] == "APPROVE-ME-1"

    # Approval requires non-empty admin_note
    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{p1['id']}/approve",
            json={"admin_note": "   "},
            headers=admin_headers,
        ).status_code
        == 400
    )

    # Approve p1 -> activates Pro monthly subscription exactly once
    app_res = client.post(
        f"/api/v1/admin/billing/payments/{p1['id']}/approve",
        json={"admin_note": "Verified in bKash merchant statement."},
        headers=admin_headers,
    )
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved"
    assert app_res.json()["subscription"]["plan_slug"] == "pro"
    assert app_res.json()["subscription"]["status"] == "active"

    # Duplicate approval rejected (409)
    dup_app = client.post(
        f"/api/v1/admin/billing/payments/{p1['id']}/approve",
        json={"admin_note": "Second try"},
        headers=admin_headers,
    )
    assert dup_app.status_code == 409

    # Customer sees approved status WITHOUT internal admin_note
    cust_p1 = client.get("/api/v1/billing/payments", headers=headers_a).json()["items"][0]
    assert cust_p1["status"] == "approved"
    assert "admin_note" not in cust_p1

    # Workspace A now has active PAID Pro sub -> approving a second payment MUST return 409 conflict
    p_conflict = client.post(
        "/api/v1/billing/payments/submit",
        json={"plan_id": ultra_id, "payment_method": "bkash", "transaction_id": "CONFLICT-ULTRA-1"},
        headers=headers_a,
    ).json()["payment"]
    conflict_res = client.post(
        f"/api/v1/admin/billing/payments/{p_conflict['id']}/approve",
        json={"admin_note": "Trying to overwrite active paid plan"},
        headers=admin_headers,
    )
    assert conflict_res.status_code == 409

    # Reject requires non-empty reason
    p_rej = client.post(
        "/api/v1/billing/payments/submit",
        json={"plan_id": pro_id, "payment_method": "bkash", "transaction_id": "REJECT-ME-1"},
        headers=headers_b,
    ).json()["payment"]
    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{p_rej['id']}/reject",
            json={"rejection_reason": "  "},
            headers=admin_headers,
        ).status_code
        == 400
    )

    rej_res = client.post(
        f"/api/v1/admin/billing/payments/{p_rej['id']}/reject",
        json={"rejection_reason": "Transaction ID not found in statement.", "admin_note": "Internal check"},
        headers=admin_headers,
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["status"] == "rejected"

    # Customer sees rejection_reason (but NOT internal admin_note)
    cust_b = client.get("/api/v1/billing/payments", headers=headers_b).json()["items"][0]
    assert cust_b["status"] == "rejected"
    assert cust_b["rejection_reason"] == "Transaction ID not found in statement."
    assert "admin_note" not in cust_b

    # Rejected payment CANNOT later be approved (409)
    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{p_rej['id']}/approve",
            json={"admin_note": "Override rejected"},
            headers=admin_headers,
        ).status_code
        == 409
    )

    # Wrong amount in DB cannot activate subscription
    with SessionLocal() as db:
        pro_plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        bad_amt = BillingPayment(
            workspace_id=ws_b_id,
            plan_id=pro_plan.id,
            payment_method="bkash",
            transaction_id="TAMPERED-AMT-1",
            amount=Decimal("10.00"),
            currency="BDT",
            status="pending",
        )
        db.add(bad_amt)
        db.commit()
        bad_amt_id = bad_amt.id

    assert (
        client.post(
            f"/api/v1/admin/billing/payments/{bad_amt_id}/approve",
            json={"admin_note": "Attempt wrong amount"},
            headers=admin_headers,
        ).status_code
        == 400
    )

    # Concurrent approval race simulation: conditional UPDATE rowcount=0 raises PaymentConflictError
    with SessionLocal() as db:
        pro_plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        race_pay = BillingPayment(
            workspace_id=ws_b_id,
            plan_id=pro_plan.id,
            payment_method="bkash",
            transaction_id="RACE-APPROVE-1",
            amount=Decimal("799.00"),
            currency="BDT",
            status="pending",
        )
        db.add(race_pay)
        db.commit()
        race_id = race_pay.id

        class _ZeroRowResult:
            rowcount = 0

        monkeypatch.setattr(db, "execute", lambda *_a, **_kw: _ZeroRowResult())
        with pytest.raises(PaymentConflictError):
            approve_payment(db, payment_id=race_id, admin_user_id=admin_id, admin_note="Race loser")

    # Verify audit logs & single active subscription for WS A
    with SessionLocal() as db:
        active_a = db.scalars(
            select(WorkspaceSubscription).where(
                WorkspaceSubscription.workspace_id == ws_a_id,
                WorkspaceSubscription.status == "active",
            )
        ).all()
        assert len(active_a) == 1
        assert db.scalars(
            select(AdminAuditLog).where(AdminAuditLog.action_type == "approve_billing_payment")
        ).all()
        assert db.scalars(
            select(AdminAuditLog).where(AdminAuditLog.action_type == "reject_billing_payment")
        ).all()
        assert db.scalars(
            select(SubscriptionEvent).where(SubscriptionEvent.event_type == "payment_approved")
        ).all()
        assert db.scalars(
            select(SubscriptionEvent).where(SubscriptionEvent.event_type == "payment_rejected")
        ).all()

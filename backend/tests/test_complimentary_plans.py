from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import uuid

from cryptography.fernet import Fernet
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
    Invoice,
    RenewalReminder,
    SubscriptionEvent,
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults
from app.services.invoice_service import queue_due_renewal_reminders
from app.services.payment_service import approve_payment, submit_manual_payment, update_payment_method
from app.services.subscription_service import add_calendar_months, expire_due_subscriptions
from app.services.usage_service import get_workspace_usage_summary


@pytest.fixture()
def comp_env(monkeypatch):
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
    monkeypatch.setattr(
        settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8")
    )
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
            headers={"kid": "comp-test-key"},
        )

    def create_user(*, role: str, email: str, ws_name: str):
        sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            ws = Workspace(name=ws_name, slug=f"ws-{uuid.uuid4().hex[:8]}", status="active")
            db.add(ws)
            db.flush()
            u = User(
                workspace_id=ws.id,
                supabase_user_id=sub,
                email=email,
                full_name=ws_name,
                role=role,
                status="active",
                is_active=True,
            )
            db.add(u)
            db.commit()
            token = make_token(str(sub), email)
            return {
                "user_id": u.id,
                "workspace_id": ws.id,
                "email": email,
                "workspace_name": ws_name,
                "headers": {"Authorization": f"Bearer {token}"},
            }

    def get_plan_id(slug: str) -> uuid.UUID:
        with TestingSessionLocal() as db:
            plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == slug))
            assert plan is not None
            return plan.id

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "create_user": create_user,
            "get_plan_id": get_plan_id,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_grant_ultra_and_pro_without_payment_updates_limits_and_audits(comp_env):
    client = comp_env["client"]
    SessionLocal = comp_env["SessionLocal"]
    admin = comp_env["create_user"](
        role="super_admin", email="admin@mj.test", ws_name="MJ Admin"
    )
    cust_a = comp_env["create_user"](
        role="customer_admin", email="alpha@cust.test", ws_name="Alpha Shop"
    )
    cust_b = comp_env["create_user"](
        role="customer_admin", email="beta@cust.test", ws_name="Beta Store"
    )
    ultra_id = comp_env["get_plan_id"]("ultra")
    pro_id = comp_env["get_plan_id"]("pro")
    free_id = comp_env["get_plan_id"]("free")

    # Free plan cannot be granted as complimentary
    r_free = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust_a["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(free_id),
            "reason": "Invalid free grant attempt",
        },
        headers=admin["headers"],
    )
    assert r_free.status_code == 400

    # Grant Ultra (3 months) to Customer A
    r_ultra = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust_a["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(ultra_id),
            "duration_months": 3,
            "reason": "Early launch partner",
            "internal_note": "Approved by founder — secret note",
        },
        headers=admin["headers"],
    )
    assert r_ultra.status_code == 200
    ultra_sub = r_ultra.json()["subscription"]
    assert ultra_sub["plan_slug"] == "ultra"
    assert ultra_sub["is_complimentary"] is True
    assert ultra_sub["grant_type"] == "complimentary"
    assert ultra_sub["payment_amount"] == 0

    starts_dt = datetime.fromisoformat(ultra_sub["starts_at"])
    expires_dt = datetime.fromisoformat(ultra_sub["expires_at"])
    expected_exp = add_calendar_months(starts_dt, 3)
    assert abs((expires_dt - expected_exp).total_seconds()) < 2

    # Grant Pro (1 month) to Customer B
    r_pro = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust_b["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(pro_id),
            "duration_months": 1,
            "reason": "Support goodwill grant",
        },
        headers=admin["headers"],
    )
    assert r_pro.status_code == 200
    assert r_pro.json()["subscription"]["plan_slug"] == "pro"

    # Zero payments, zero invoices created
    with SessionLocal() as db:
        assert db.scalars(select(BillingPayment)).all() == []
        assert db.scalars(select(Invoice)).all() == []

        # Audit log & SubscriptionEvent verified
        audits = list(
            db.scalars(
                select(AdminAuditLog).where(
                    AdminAuditLog.action_type == "admin_complimentary_subscription"
                )
            ).all()
        )
        assert len(audits) == 2
        alpha_audit = next(a for a in audits if json.loads(a.metadata_json)["workspace_id"] == str(cust_a["workspace_id"]))
        assert alpha_audit.admin_user_id == admin["user_id"]
        alpha_meta = json.loads(alpha_audit.metadata_json)
        assert alpha_meta["reason"] == "Early launch partner"
        assert alpha_meta["internal_note"] == "Approved by founder — secret note"
        assert alpha_meta["duration_months"] == 3
        assert alpha_meta["payment_amount"] == 0

        events = list(
            db.scalars(
                select(SubscriptionEvent).where(
                    SubscriptionEvent.event_type == "admin_complimentary_activation"
                )
            ).all()
        )
        assert len(events) == 2

        # Usage summary immediately recognizes Ultra limits for Customer A & Pro for Customer B
        usage_a = get_workspace_usage_summary(db, cust_a["workspace_id"])
        assert usage_a["plan"]["slug"] == "ultra"
        comments_metric_a = next(m for m in usage_a["metrics"] if m["metric"] == "comments")
        assert comments_metric_a["limit"] == 3000

        usage_b = get_workspace_usage_summary(db, cust_b["workspace_id"])
        assert usage_b["plan"]["slug"] == "pro"
        comments_metric_b = next(m for m in usage_b["metrics"] if m["metric"] == "comments")
        assert comments_metric_b["limit"] == 1000

    # Customer A billing API shows Complimentary Plan, ৳0, and NEVER leaks internal_note/reason
    sub_resp_a = client.get("/api/v1/billing/subscription", headers=cust_a["headers"])
    assert sub_resp_a.status_code == 200
    body_a = sub_resp_a.json()
    assert body_a["is_complimentary"] is True
    assert body_a["grant_type"] == "complimentary"
    assert body_a["payment_amount"] == 0
    assert body_a["plan"]["slug"] == "ultra"
    assert "secret note" not in sub_resp_a.text
    assert "Early launch partner" not in sub_resp_a.text

    # Customer A renewal eligibility is False (no fake renewal payment prompt)
    ren_a = client.get("/api/v1/billing/renewal", headers=cust_a["headers"])
    assert ren_a.status_code == 200
    assert ren_a.json()["eligible_for_renewal"] is False

    # Business overview: MRR MUST be 0 and revenue MUST be 0 from complimentary grants!
    ov = client.get("/api/v1/admin/billing/business-overview", headers=admin["headers"])
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["revenue"]["mrr"] == 0
    assert ov_data["revenue"]["total_verified_revenue"] == 0
    assert ov_data["overview"]["complimentary_subscriptions"] == 2
    assert ov_data["overview"]["paid_active_subscriptions"] == 0

    # Complimentary summary endpoint
    sum_resp = client.get("/api/v1/admin/billing/complimentary/summary", headers=admin["headers"])
    assert sum_resp.status_code == 200
    s_data = sum_resp.json()
    assert s_data["total_complimentary"] == 2
    assert s_data["active_complimentary"] == 2
    assert s_data["total_customers"] == 2
    assert s_data["active_paid_subscriptions"] == 0

    # Customer search works by email, user ID, workspace name, and workspace ID
    for q in [
        "alpha@cust.test",
        str(cust_a["user_id"]),
        "Alpha Shop",
        str(cust_a["workspace_id"]),
    ]:
        sr = client.get(f"/api/v1/admin/billing/customers?search={q}", headers=admin["headers"])
        assert sr.status_code == 200
        assert any(i["workspace_id"] == str(cust_a["workspace_id"]) for i in sr.json()["items"])

    # Grant history & detail endpoints
    hist = client.get("/api/v1/admin/billing/complimentary", headers=admin["headers"])
    assert hist.status_code == 200
    assert hist.json()["total"] == 2
    detail = client.get(
        f"/api/v1/admin/billing/complimentary/{ultra_sub['id']}",
        headers=admin["headers"],
    )
    assert detail.status_code == 200
    d_body = detail.json()
    assert d_body["internal_note"] == "Approved by founder — secret note"
    assert d_body["payment_amount"] == 0
    assert d_body["plan_limits"]["comments_per_day"] == 3000
    assert len(d_body["events"]) >= 1


def test_complimentary_durations_custom_and_no_expiry_and_duplicate_protection(comp_env):
    client = comp_env["client"]
    SessionLocal = comp_env["SessionLocal"]
    admin = comp_env["create_user"](
        role="super_admin", email="admin2@mj.test", ws_name="MJ Admin 2"
    )
    cust = comp_env["create_user"](
        role="customer_admin", email="dur@cust.test", ws_name="Duration Workspace"
    )
    biz_id = comp_env["get_plan_id"]("business")
    pro_id = comp_env["get_plan_id"]("pro")

    # 6 months
    r6 = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(pro_id),
            "duration_months": 6,
            "reason": "Six month promo",
        },
        headers=admin["headers"],
    )
    assert r6.status_code == 200
    s6 = r6.json()["subscription"]
    assert abs((datetime.fromisoformat(s6["expires_at"]) - add_calendar_months(datetime.fromisoformat(s6["starts_at"]), 6)).total_seconds()) < 2

    # Custom expiry replacing active -> enforces single active subscription!
    custom_end = (datetime.now(timezone.utc) + timedelta(days=45)).replace(microsecond=0)
    rc = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(biz_id),
            "custom_expires_at": custom_end.isoformat(),
            "reason": "Custom campaign expiry",
        },
        headers=admin["headers"],
    )
    assert rc.status_code == 200
    sc = rc.json()["subscription"]
    assert sc["plan_slug"] == "business"
    assert abs((datetime.fromisoformat(sc["expires_at"]) - custom_end).total_seconds()) < 2

    # No expiry grant
    rn = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(biz_id),
            "no_expiry": True,
            "reason": "Lifetime partner workspace",
        },
        headers=admin["headers"],
    )
    assert rn.status_code == 200
    sn = rn.json()["subscription"]
    assert sn["expires_at"] is None
    assert sn["no_expiry"] is True

    # Cannot combine no_expiry + custom_expires_at
    rb = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(biz_id),
            "no_expiry": True,
            "custom_expires_at": custom_end.isoformat(),
            "reason": "Invalid combo",
        },
        headers=admin["headers"],
    )
    assert rb.status_code == 400

    # Cannot use no_expiry on non-complimentary action
    r_bad_action = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust["workspace_id"]),
            "action": "assign_plan",
            "plan_id": str(biz_id),
            "no_expiry": True,
            "reason": "Should be rejected",
        },
        headers=admin["headers"],
    )
    assert r_bad_action.status_code == 400

    # Cannot extend a no-expiry subscription
    r_ext = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(cust["workspace_id"]),
            "action": "extend",
            "duration_months": 1,
            "reason": "Cannot extend unlimited",
        },
        headers=admin["headers"],
    )
    assert r_ext.status_code == 400

    # Exactly ONE active subscription row in DB, and expire_due_subscriptions keeps no_expiry active
    with SessionLocal() as db:
        expire_due_subscriptions(
            db,
            workspace_id=cust["workspace_id"],
            now=datetime.now(timezone.utc) + timedelta(days=3650),
            commit=True,
        )
        active_rows = list(
            db.scalars(
                select(WorkspaceSubscription).where(
                    WorkspaceSubscription.workspace_id == cust["workspace_id"],
                    WorkspaceSubscription.status == "active",
                )
            ).all()
        )
        assert len(active_rows) == 1
        assert str(active_rows[0].id) == sn["id"]

        # Renewal reminders skip no-expiry / complimentary
        rems = queue_due_renewal_reminders(db, workspace_id=cust["workspace_id"])
        assert rems == []
        assert db.scalars(select(RenewalReminder)).all() == []


def test_revoke_complimentary_protects_paid_subscriptions_and_enforces_auth(comp_env):
    client = comp_env["client"]
    SessionLocal = comp_env["SessionLocal"]
    admin = comp_env["create_user"](
        role="super_admin", email="admin3@mj.test", ws_name="MJ Admin 3"
    )
    paid_cust = comp_env["create_user"](
        role="customer_admin", email="paid@cust.test", ws_name="Paid Workspace"
    )
    comp_cust = comp_env["create_user"](
        role="customer_admin", email="comp@cust.test", ws_name="Comp Workspace"
    )
    pro_id = comp_env["get_plan_id"]("pro")
    ultra_id = comp_env["get_plan_id"]("ultra")

    # Unauthorized customer cannot grant, inspect summary/list, or revoke
    assert client.get("/api/v1/admin/billing/complimentary/summary").status_code == 401
    assert client.get("/api/v1/admin/billing/complimentary/summary", headers=paid_cust["headers"]).status_code == 403
    assert client.get("/api/v1/admin/billing/complimentary", headers=paid_cust["headers"]).status_code == 403
    assert client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(comp_cust["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(ultra_id),
            "reason": "Unauthorized attempt",
        },
        headers=paid_cust["headers"],
    ).status_code == 403

    # Create a REAL approved paid subscription for paid_cust
    with SessionLocal() as db:
        update_payment_method(
            db,
            method_code="bkash",
            admin_user_id=admin["user_id"],
            account_identifier="01700000000",
            instructions="Send money and provide TrxID",
            is_enabled=True,
            provided_fields={"account_identifier", "instructions", "is_enabled"},
        )
        pay = submit_manual_payment(
            db,
            workspace_id=paid_cust["workspace_id"],
            actor_id=paid_cust["user_id"],
            plan_id=pro_id,
            payment_method="bkash",
            transaction_id="BKASHREAL123",
        )
        _approved_pay, paid_sub = approve_payment(
            db,
            payment_id=pay.id,
            admin_user_id=admin["user_id"],
            admin_note="Verified payment",
        )
        paid_sub_id = paid_sub.id

    # Grant complimentary Ultra (expiring in 3 days) to comp_cust
    soon_end = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)
    rc = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(comp_cust["workspace_id"]),
            "action": "activate_complimentary",
            "plan_id": str(ultra_id),
            "custom_expires_at": soon_end.isoformat(),
            "reason": "Trial partnership",
        },
        headers=admin["headers"],
    )
    assert rc.status_code == 200
    comp_sub_id = rc.json()["subscription"]["id"]

    # Business overview counts ONLY the paid Pro sub in MRR (799), NOT the complimentary Ultra (1499)!
    ov = client.get("/api/v1/admin/billing/business-overview", headers=admin["headers"]).json()
    assert ov["revenue"]["mrr"] == 799
    assert ov["revenue"]["total_verified_revenue"] == 799
    assert ov["overview"]["paid_active_subscriptions"] == 1
    assert ov["overview"]["complimentary_subscriptions"] == 1

    # Expiring soon count sees the 3-day complimentary grant
    sum_before = client.get("/api/v1/admin/billing/complimentary/summary", headers=admin["headers"]).json()
    assert sum_before["expiring_soon"] == 1
    assert sum_before["active_paid_subscriptions"] == 1

    # Paid subscription CANNOT be fetched via complimentary detail (404)
    assert (
        client.get(f"/api/v1/admin/billing/complimentary/{paid_sub_id}", headers=admin["headers"]).status_code
        == 404
    )

    # Paid subscription CANNOT be revoked via revoke_complimentary (409)!
    r_bad_rev = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(paid_cust["workspace_id"]),
            "action": "revoke_complimentary",
            "reason": "Accidental revoke attempt on paid",
        },
        headers=admin["headers"],
    )
    assert r_bad_rev.status_code == 409

    # Paid subscription stays active!
    with SessionLocal() as db:
        ps = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.id == paid_sub_id))
        assert ps is not None and ps.status == "active"

    # Complimentary subscription CAN be revoked cleanly
    r_rev = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(comp_cust["workspace_id"]),
            "action": "revoke_complimentary",
            "reason": "Partnership concluded",
        },
        headers=admin["headers"],
    )
    assert r_rev.status_code == 200
    assert r_rev.json()["status"] == "revoked"

    # History shows status="revoked", usage reverts to Free limits, paid sub untouched
    hist = client.get("/api/v1/admin/billing/complimentary?status=revoked", headers=admin["headers"]).json()
    assert hist["total"] == 1
    assert hist["items"][0]["id"] == comp_sub_id
    assert hist["items"][0]["revoke_reason"] == "Partnership concluded"

    with SessionLocal() as db:
        usage_comp = get_workspace_usage_summary(db, comp_cust["workspace_id"])
        assert usage_comp["plan"]["slug"] == "free"
        ps = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.id == paid_sub_id))
        assert ps is not None and ps.status == "active"
        rev_audit = db.scalar(
            select(AdminAuditLog).where(
                AdminAuditLog.action_type == "admin_revoke_complimentary_subscription"
            )
        )
        assert rev_audit is not None

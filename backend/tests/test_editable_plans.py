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
from app.models import AdminAuditLog, Invoice, SubscriptionPlan, User, Workspace
from app.services.billing_seed import seed_billing_defaults
from app.services.payment_service import approve_payment, submit_manual_payment, update_payment_method
from app.services.usage_service import (
    SubscriptionLimitExceededError,
    enforce_usage_limit,
    increment_usage,
)


@pytest.fixture()
def plan_env(monkeypatch):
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
            headers={"kid": "plan-edit-key"},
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
                "headers": {"Authorization": f"Bearer {token}"},
            }

    def get_plan_id(slug: str) -> uuid.UUID:
        with TestingSessionLocal() as db:
            p = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == slug))
            assert p is not None
            return p.id

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "create_user": create_user,
            "get_plan_id": get_plan_id,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_edit_free_plan_limit_updates_live_usage_and_remaining_immediately(plan_env):
    client = plan_env["client"]
    SessionLocal = plan_env["SessionLocal"]
    admin = plan_env["create_user"](role="super_admin", email="adm@mj.test", ws_name="Admin HQ")
    cust = plan_env["create_user"](role="customer_admin", email="free@mj.test", ws_name="Free Shop")
    free_id = plan_env["get_plan_id"]("free")

    # Simulate customer hitting the 50/50 daily Messenger quota
    with SessionLocal() as db:
        increment_usage(db, cust["workspace_id"], "messenger", amount=50, commit=True)
        with pytest.raises(SubscriptionLimitExceededError) as exc_info:
            enforce_usage_limit(db, cust["workspace_id"], "messenger", increment=1)
        assert exc_info.value.used == 50
        assert exc_info.value.limit == 50

    usage_before = client.get("/api/v1/billing/usage", headers=cust["headers"]).json()
    msg_before = next(m for m in usage_before["metrics"] if m["metric"] == "messenger")
    assert msg_before["used"] == 50
    assert msg_before["limit"] == 50
    assert msg_before["remaining"] == 0

    # Unauthorized callers cannot edit plans
    assert client.patch(f"/api/v1/admin/billing/plans/{free_id}", json={"name": "Hack"}).status_code == 401
    assert (
        client.patch(
            f"/api/v1/admin/billing/plans/{free_id}",
            json={"name": "Hack"},
            headers=cust["headers"],
        ).status_code
        == 403
    )

    # Free plan guardrails
    assert (
        client.patch(
            f"/api/v1/admin/billing/plans/{free_id}",
            json={"monthly_price": 100},
            headers=admin["headers"],
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/admin/billing/plans/{free_id}",
            json={"is_active": False},
            headers=admin["headers"],
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/admin/billing/plans/{free_id}",
            json={"limits": {"messenger_per_day": True}},
            headers=admin["headers"],
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/admin/billing/plans/{free_id}",
            json={"limits": {"bogus_key": 99}},
            headers=admin["headers"],
        ).status_code
        == 400
    )

    # Admin raises Free messenger_per_day from 50 -> 100 and toggles priority_support -> True
    r_patch = client.patch(
        f"/api/v1/admin/billing/plans/{free_id}",
        json={
            "limits": {"messenger_per_day": 100},
            "features": {"priority_support": True},
        },
        headers=admin["headers"],
    )
    assert r_patch.status_code == 200
    updated = r_patch.json()
    assert updated["limits"]["messenger_per_day"] == 100
    assert updated["features"]["priority_support"] is True
    # Unchanged keys preserved
    assert updated["limits"]["comments_per_day"] == 100
    assert updated["limits"]["pages"] == 1

    # Public plans API immediately reflects the updated Free plan
    pub_plans = client.get("/api/v1/billing/plans").json()["items"]
    free_pub = next(p for p in pub_plans if p["slug"] == "free")
    assert free_pub["limits"]["messenger_per_day"] == 100
    assert free_pub["features"]["priority_support"] is True

    # Customer immediately sees 50 used / 100 limit / 50 remaining!
    usage_after = client.get("/api/v1/billing/usage", headers=cust["headers"]).json()
    msg_after = next(m for m in usage_after["metrics"] if m["metric"] == "messenger")
    assert msg_after["used"] == 50
    assert msg_after["limit"] == 100
    assert msg_after["remaining"] == 50

    # Message #51 is now ALLOWED, and sending it updates remaining to 49!
    with SessionLocal() as db:
        check = enforce_usage_limit(db, cust["workspace_id"], "messenger", increment=1)
        assert check is not None and check.allowed is True
        increment_usage(db, cust["workspace_id"], "messenger", amount=1, commit=True)

        # Audit log records before/after snapshot
        audit = db.scalar(
            select(AdminAuditLog).where(AdminAuditLog.action_type == "admin_update_billing_plan")
        )
        assert audit is not None
        meta = json.loads(audit.metadata_json)
        assert meta["before"]["limits"]["messenger_per_day"] == 50
        assert meta["after"]["limits"]["messenger_per_day"] == 100

    usage_next = client.get("/api/v1/billing/usage", headers=cust["headers"]).json()
    msg_next = next(m for m in usage_next["metrics"] if m["metric"] == "messenger")
    assert msg_next["used"] == 51
    assert msg_next["limit"] == 100
    assert msg_next["remaining"] == 49


def test_editing_paid_plan_price_preserves_existing_invoice_snapshot(plan_env):
    client = plan_env["client"]
    SessionLocal = plan_env["SessionLocal"]
    admin = plan_env["create_user"](role="super_admin", email="adm2@mj.test", ws_name="Admin 2")
    cust = plan_env["create_user"](role="customer_admin", email="pro@mj.test", ws_name="Pro Shop")
    pro_id = plan_env["get_plan_id"]("pro")

    with SessionLocal() as db:
        update_payment_method(
            db,
            method_code="bkash",
            admin_user_id=admin["user_id"],
            account_identifier="01700000001",
            instructions="Send money",
            is_enabled=True,
            provided_fields={"account_identifier", "instructions", "is_enabled"},
        )
        pay = submit_manual_payment(
            db,
            workspace_id=cust["workspace_id"],
            actor_id=cust["user_id"],
            plan_id=pro_id,
            payment_method="bkash",
            transaction_id="BKASHINV999",
        )
        approve_payment(db, payment_id=pay.id, admin_user_id=admin["user_id"], admin_note="Verified")
        inv_before = db.scalar(select(Invoice))
        assert inv_before is not None and Decimal(inv_before.amount) == Decimal("799.00")

    # Admin updates Pro price 799 -> 999 and name -> "Pro Plus"
    r = client.patch(
        f"/api/v1/admin/billing/plans/{pro_id}",
        json={"name": "Pro Plus", "monthly_price": 999},
        headers=admin["headers"],
    )
    assert r.status_code == 200
    assert r.json()["name"] == "Pro Plus"
    assert r.json()["monthly_price"] == 999

    # Existing invoice snapshot remains untouched at ৳799 / "Pro"
    with SessionLocal() as db:
        inv_after = db.scalar(select(Invoice))
        assert inv_after is not None
        assert Decimal(inv_after.amount) == Decimal("799.00")
        assert inv_after.plan_name == "Pro"

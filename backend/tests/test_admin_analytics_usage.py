from datetime import datetime, timedelta, timezone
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
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults


@pytest.fixture()
def admin_usage_env(monkeypatch):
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

    def make_headers(sub: uuid.UUID, email: str):
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": str(sub),
                "email": email,
                "aud": "authenticated",
                "iss": issuer,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "admin-usage-key"},
        )
        return {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "make_headers": make_headers,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_admin_analytics_usage_uses_active_workspace_subscriptions_and_enforces_rbac(admin_usage_env):
    client = admin_usage_env["client"]
    SessionLocal = admin_usage_env["SessionLocal"]
    make_headers = admin_usage_env["make_headers"]
    now = datetime.now(timezone.utc)

    admin_sub = uuid.uuid4()
    cust_sub = uuid.uuid4()

    with SessionLocal() as db:
        plans = {
            p.slug: p
            for p in db.scalars(select(SubscriptionPlan)).all()
        }

        ws_pro = Workspace(name="Active Pro", slug="ws-active-pro", status="active")
        ws_comp = Workspace(name="Comp Ultra", slug="ws-comp-ultra", status="active")
        ws_expired = Workspace(name="Expired Biz", slug="ws-expired-biz", status="active")
        ws_cancelled = Workspace(name="Cancelled Pro", slug="ws-cancelled-pro", status="active")
        ws_free = Workspace(name="No Sub Free", slug="ws-no-sub-free", status="active")
        db.add_all([ws_pro, ws_comp, ws_expired, ws_cancelled, ws_free])
        db.flush()

        admin_user = User(
            workspace_id=ws_free.id,
            supabase_user_id=admin_sub,
            email="super@mj.test",
            full_name="Main Admin",
            role="super_admin",
            status="active",
            is_active=True,
        )
        cust_user = User(
            workspace_id=ws_pro.id,
            supabase_user_id=cust_sub,
            email="customer@mj.test",
            full_name="Customer",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        db.add_all([admin_user, cust_user])

        db.add_all([
            WorkspaceSubscription(
                workspace_id=ws_pro.id,
                plan_id=plans["pro"].id,
                status="active",
                billing_cycle="monthly",
                starts_at=now - timedelta(days=2),
                expires_at=now + timedelta(days=28),
            ),
            # No-expiry active complimentary Ultra subscription
            WorkspaceSubscription(
                workspace_id=ws_comp.id,
                plan_id=plans["ultra"].id,
                status="active",
                billing_cycle="monthly",
                starts_at=now - timedelta(days=5),
                expires_at=None,
            ),
            # Past expiry timestamp even with status='active' must fall back to 'free'
            WorkspaceSubscription(
                workspace_id=ws_expired.id,
                plan_id=plans["business"].id,
                status="active",
                billing_cycle="monthly",
                starts_at=now - timedelta(days=40),
                expires_at=now - timedelta(days=1),
            ),
            # Cancelled paid subscription must fall back to 'free'
            WorkspaceSubscription(
                workspace_id=ws_cancelled.id,
                plan_id=plans["pro"].id,
                status="cancelled",
                billing_cycle="monthly",
                starts_at=now - timedelta(days=20),
                expires_at=now + timedelta(days=10),
            ),
        ])
        db.commit()

    admin_headers = make_headers(admin_sub, "super@mj.test")
    cust_headers = make_headers(cust_sub, "customer@mj.test")

    # Unauthenticated & customer accounts denied
    assert client.get("/api/v1/admin/analytics/usage").status_code == 401
    assert client.get("/api/v1/admin/analytics/usage", headers=cust_headers).status_code == 403

    resp = client.get("/api/v1/admin/analytics/usage", headers=admin_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_users"] == 2

    plan_counts = {row["plan"]: row["workspaces"] for row in body["by_plan"]}
    assert plan_counts == {
        "pro": 1,
        "ultra": 1,
        "free": 3,
    }
    assert "business" not in plan_counts

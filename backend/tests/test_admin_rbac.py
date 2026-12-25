from datetime import datetime, timedelta, timezone
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models.audit_log import AdminAuditLog
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.user import User
from app.models.workspace import Workspace


@pytest.fixture()
def admin_test_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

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
            headers={"kid": "test-key"},
        )

    yield TestingSessionLocal, make_token

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_rbac_admin_actions_analytics_and_audit(admin_test_env):
    SessionLocal, make_token = admin_test_env
    client = TestClient(app)

    admin_sub = uuid.uuid4()
    customer_sub = uuid.uuid4()

    # Seed Super Admin in DB (bootstrap-style, never via normal login)
    with SessionLocal() as db:
        admin_ws = Workspace(name="MJ Platform Admin", slug="mj-platform-admin", status="active")
        db.add(admin_ws)
        db.flush()
        admin_user = User(
            workspace_id=admin_ws.id,
            supabase_user_id=admin_sub,
            email="adasr0099@gmail.com",
            full_name="Platform Super Admin",
            role="super_admin",
            status="active",
            is_active=True,
        )
        db.add(admin_user)
        db.commit()

    admin_token = make_token(str(admin_sub), "adasr0099@gmail.com")
    customer_token = make_token(str(customer_sub), "customer@mj.example")

    # 1. Customer logs in -> gets customer_admin role and own workspace
    c_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {customer_token}"})
    assert c_me.status_code == 200
    assert c_me.json()["user"]["role"] == "customer_admin"
    customer_id = c_me.json()["user"]["id"]
    customer_ws_id = c_me.json()["workspace"]["id"]

    # 2. Customer cannot access Super Admin endpoints -> 403
    assert (
        client.get(
            "/api/v1/admin/dashboard",
            headers={"Authorization": f"Bearer {customer_token}"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/admin/users",
            headers={"Authorization": f"Bearer {customer_token}"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/admin/system/health",
            headers={"Authorization": f"Bearer {customer_token}"},
        ).status_code
        == 403
    )

    # 3. Seed real page + reply log in customer workspace
    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=uuid.UUID(customer_ws_id),
            fb_page_id="fb-12345",
            name="Customer Test Page",
            is_connected=True,
            automation_enabled=True,
        )
        db.add(page)
        db.add(
            ReplyLog(
                workspace_id=uuid.UUID(customer_ws_id),
                platform="Comment",
                customer_name="Buyer",
                original_text="Price?",
                generated_reply="BDT 1000",
                status="success",
            )
        )
        db.commit()
        page_id = str(page.id)

    # 4. Super Admin accesses dashboard & analytics with real counts
    dash = client.get(
        "/api/v1/admin/dashboard?range=7d",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert dash.status_code == 200
    stats = dash.json()["stats"]
    assert stats["total_users"] == 2
    assert stats["total_pages"] == 1
    assert stats["total_comments_processed"] == 1

    # 5. Super Admin pauses automation -> confirmed and audited
    pause_res = client.post(
        f"/api/v1/admin/automations/{page_id}/action",
        json={"action": "pause"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert pause_res.status_code == 200
    assert pause_res.json()["automation_enabled"] is False

    # 6. Super Admin suspends and reactivates customer user
    susp_res = client.patch(
        f"/api/v1/admin/users/{customer_id}/status",
        json={"status": "suspended"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert susp_res.status_code == 200
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {customer_token}"}).status_code
        == 403
    )

    react_res = client.patch(
        f"/api/v1/admin/users/{customer_id}/status",
        json={"status": "active"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert react_res.status_code == 200
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {customer_token}"}).status_code
        == 200
    )

    # 7. Super Admin suspends workspace -> customer blocked (403) without data loss
    ws_susp = client.patch(
        f"/api/v1/admin/workspaces/{customer_ws_id}/status",
        json={"status": "suspended"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert ws_susp.status_code == 200
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {customer_token}"}).status_code
        == 403
    )

    # 8. Audit logs recorded all privileged actions
    logs_res = client.get(
        "/api/v1/admin/activity-logs",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert logs_res.status_code == 200
    action_types = {item["action_type"] for item in logs_res.json()["items"]}
    assert {
        "pause_automation",
        "suspend_user",
        "reactivate_user",
        "suspend_workspace",
    }.issubset(action_types)

    with SessionLocal() as db:
        assert db.scalar(select(func.count(AdminAuditLog.id))) >= 4


def test_normal_login_never_promotes_by_email(admin_test_env):
    _SessionLocal, make_token = admin_test_env
    client = TestClient(app)

    # Even if someone logs in with adasr0099@gmail.com without bootstrap, role stays customer_admin
    token = make_token(str(uuid.uuid4()), "adasr0099@gmail.com")
    res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert res.json()["user"]["role"] == "customer_admin"

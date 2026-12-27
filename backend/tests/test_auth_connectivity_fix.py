from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import uuid

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt import PyJWKClientConnectionError
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import (
    Comment,
    FacebookPage,
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults


@pytest.fixture()
def auth_conn_env(monkeypatch, tmp_path):
    db_path = tmp_path / "auth_connectivity_test.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=QueuePool,
        pool_size=6,
        max_overflow=6,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_wal(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()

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

    def make_token(sub: str, email: str, *, exp_offset_sec: int = 900):
        now = datetime.now(timezone.utc)
        return jwt.encode(
            {
                "sub": sub,
                "email": email,
                "aud": "authenticated",
                "iss": issuer,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(seconds=exp_offset_sec)).timestamp()),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "auth-fix-key"},
        )

    def create_customer(email: str, ws_name: str, *, plan_slug: str = "free"):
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
                role="customer_admin",
                status="active",
                is_active=True,
                last_login_at=datetime.now(timezone.utc) - timedelta(hours=1),
            )
            db.add(u)
            if plan_slug != "free":
                plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == plan_slug))
                now = datetime.now(timezone.utc)
                db.add(
                    WorkspaceSubscription(
                        workspace_id=ws.id,
                        plan_id=plan.id,
                        status="active",
                        billing_cycle="monthly",
                        starts_at=now,
                        expires_at=now + timedelta(days=30),
                    )
                )
            db.commit()
            return {
                "sub": str(sub),
                "user_id": u.id,
                "workspace_id": ws.id,
                "email": email,
                "headers": {"Authorization": f"Bearer {make_token(str(sub), email)}"},
            }

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "create_customer": create_customer,
            "make_token": make_token,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_unauthorized_expired_and_jwks_outage_responses(auth_conn_env, monkeypatch):
    client = auth_conn_env["client"]
    cust = auth_conn_env["create_customer"]("exp@test.local", "Exp Workspace")

    # Missing header -> 401
    assert client.get("/api/v1/dashboard").status_code == 401
    assert client.get("/api/v1/billing/subscription").status_code == 401
    assert client.get("/api/v1/billing/usage").status_code == 401

    # Malformed token -> 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401

    # Expired token -> 401
    expired_tok = auth_conn_env["make_token"](cust["sub"], cust["email"], exp_offset_sec=-120)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401

    # Transient JWKS outage -> 503 (NOT 401, so frontend won't falsely log users out!)
    class _BrokenJWKClient:
        def get_signing_key_from_jwt(self, _token):
            raise PyJWKClientConnectionError("JWKS endpoint temporarily unreachable")

    monkeypatch.setattr("app.core.security._get_jwk_client", lambda _url: _BrokenJWKClient())
    resp = client.get("/api/v1/auth/me", headers=cust["headers"])
    assert resp.status_code == 503


def test_two_simultaneous_customers_isolated_and_concurrent(auth_conn_env):
    client = auth_conn_env["client"]
    SessionLocal = auth_conn_env["SessionLocal"]

    cust_a = auth_conn_env["create_customer"]("a@shop.local", "Shop Alpha", plan_slug="pro")
    cust_b = auth_conn_env["create_customer"]("b@shop.local", "Shop Beta", plan_slug="free")

    with SessionLocal() as db:
        page_a = FacebookPage(
            workspace_id=cust_a["workspace_id"],
            fb_page_id="fb_alpha_1",
            name="Alpha Secret Page",
            connection_status="connected",
            is_connected=True,
        )
        page_b = FacebookPage(
            workspace_id=cust_b["workspace_id"],
            fb_page_id="fb_beta_1",
            name="Beta Only Page",
            connection_status="connected",
            is_connected=True,
        )
        db.add_all([page_a, page_b])
        db.flush()
        db.add(
            Comment(
                workspace_id=cust_a["workspace_id"],
                facebook_page_id=page_a.id,
                fb_comment_id="c_alpha_1",
                customer_name="Alpha Buyer",
                comment_text="Price?",
                reply_status="replied",
                meta_reply_id="mr_alpha_1",
            )
        )
        db.add(
            Comment(
                workspace_id=cust_b["workspace_id"],
                facebook_page_id=page_b.id,
                fb_comment_id="c_beta_1",
                customer_name="Beta Buyer",
                comment_text="Available?",
                reply_status="pending",
            )
        )
        db.commit()
        page_a_id = str(page_a.id)
        page_b_id = str(page_b.id)

    # Fire concurrent dashboard/subscription/usage/auth calls for BOTH customers simultaneously
    # (exercises conditional last_login_at update and workspace isolation under load).
    tasks = [
        ("/api/v1/auth/me", cust_a["headers"], "a"),
        ("/api/v1/dashboard?range=7d", cust_a["headers"], "a_dash"),
        ("/api/v1/billing/subscription", cust_a["headers"], "a_sub"),
        ("/api/v1/billing/usage", cust_a["headers"], "a_use"),
        ("/api/v1/pages", cust_a["headers"], "a_pages"),
        ("/api/v1/auth/me", cust_b["headers"], "b"),
        ("/api/v1/dashboard?range=7d", cust_b["headers"], "b_dash"),
        ("/api/v1/billing/subscription", cust_b["headers"], "b_sub"),
        ("/api/v1/billing/usage", cust_b["headers"], "b_use"),
        ("/api/v1/pages", cust_b["headers"], "b_pages"),
    ]

    results = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(client.get, path, headers=hdrs): key for path, hdrs, key in tasks}
        for fut, key in futs.items():
            results[key] = fut.result()

    for key, resp in results.items():
        assert resp.status_code == 200, f"{key} failed: {resp.status_code} {resp.text}"

    # Verify strict isolation
    assert results["a_sub"].json()["plan"]["slug"] == "pro"
    assert results["b_sub"].json()["has_subscription"] is False
    assert results["a_use"].json()["plan"]["slug"] == "pro"
    assert results["b_use"].json()["plan"]["slug"] == "free"
    assert results["a_dash"].json()["metrics"]["total_comments"] == 1
    assert results["b_dash"].json()["metrics"]["total_comments"] == 1
    assert "Beta Only Page" not in results["a_pages"].text
    assert "Alpha Secret Page" not in results["b_pages"].text

    # Cross-workspace page filter rejected
    assert client.get(f"/api/v1/dashboard?page_id={page_b_id}", headers=cust_a["headers"]).status_code == 404
    assert client.get(f"/api/v1/dashboard?page_id={page_a_id}", headers=cust_b["headers"]).status_code == 404

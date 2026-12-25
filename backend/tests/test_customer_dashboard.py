from datetime import datetime, timedelta, timezone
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
from app.core.encryption import encrypt_token
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models.comment import Comment
from app.models.facebook_page import FacebookPage


@pytest.fixture()
def dash_env(monkeypatch):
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
    monkeypatch.setattr(settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)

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
            headers={"kid": "dash-k1"},
        )

    yield TestingSessionLocal, make_token

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_real_dashboard_zero_state_live_counts_and_isolation(dash_env):
    SessionLocal, make_token = dash_env
    client = TestClient(app)

    tok_a = make_token(str(uuid.uuid4()), "dash_a@mj.test")
    tok_b = make_token(str(uuid.uuid4()), "dash_b@mj.test")

    me_a = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_a}"}).json()
    client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_b}"})
    ws_a_id = uuid.UUID(me_a["workspace"]["id"])

    # 1. Brand new workspace shows strictly zeros and empty charts
    empty = client.get("/api/v1/dashboard?range=7d", headers={"Authorization": f"Bearer {tok_a}"})
    assert empty.status_code == 200
    em = empty.json()["metrics"]
    assert em["connected_pages"] == 0
    assert em["total_comments"] == 0
    assert em["successful_replies"] == 0
    assert em["failed_replies"] == 0
    assert em["pending_comments"] == 0
    assert em["active_automations"] == 0
    assert em["messenger_messages"] == 0
    assert em["reply_success_rate"] == 0.0
    assert empty.json()["charts"]["comments_over_time"] == []
    assert empty.json()["charts"]["page_volume"] == []
    assert empty.json()["recent_activity"] == []
    assert empty.json()["messenger_connected"] is False

    # Normal user cannot access Super Admin global dashboard
    assert client.get("/api/v1/admin/dashboard", headers={"Authorization": f"Bearer {tok_a}"}).status_code == 403

    # 2. Connect a Page -> connected_pages & active_automations become 1
    now = datetime.now(timezone.utc)
    full_perms = [
        "pages_show_list",
        "pages_read_engagement",
        "pages_read_user_content",
        "pages_manage_engagement",
        "pages_manage_metadata",
    ]
    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=ws_a_id,
            fb_page_id="DASH_P1",
            name="Dash Store",
            encrypted_page_access_token=encrypt_token("TOK"),
            connection_status="connected",
            is_connected=True,
            automation_enabled=True,
            token_is_valid=True,
            webhook_subscribed=True,
            webhook_subscribed_fields=json.dumps(["feed"]),
            granted_permissions=json.dumps(full_perms),
            connected_at=now,
        )
        db.add(page)
        db.flush()
        page_id = page.id
        db.commit()

    after_page = client.get("/api/v1/dashboard?range=all", headers={"Authorization": f"Bearer {tok_a}"}).json()
    assert after_page["metrics"]["connected_pages"] == 1
    assert after_page["metrics"]["active_automations"] == 1

    # 3. Add real comments (1 replied w/ meta_reply_id, 1 failed w/ retry_count=3, 1 pending)
    with SessionLocal() as db:
        db.add_all(
            [
                Comment(
                    workspace_id=ws_a_id,
                    facebook_page_id=page_id,
                    fb_comment_id="C1",
                    customer_name="User 1",
                    comment_text="price?",
                    reply_status="replied",
                    reply_mode="auto",
                    reply_text="Check inbox!",
                    meta_reply_id="MR1",
                    processed_at=now,
                ),
                Comment(
                    workspace_id=ws_a_id,
                    facebook_page_id=page_id,
                    fb_comment_id="C2",
                    customer_name="User 2",
                    comment_text="location?",
                    reply_status="failed",
                    reply_mode="auto",
                    error_message="Temporary error",
                    retry_count=3,
                    processed_at=now,
                ),
                Comment(
                    workspace_id=ws_a_id,
                    facebook_page_id=page_id,
                    fb_comment_id="C3",
                    customer_name="User 3",
                    comment_text="hello",
                    reply_status="pending",
                    reply_mode="auto",
                ),
            ]
        )
        db.commit()

    stats = client.get("/api/v1/dashboard?range=today", headers={"Authorization": f"Bearer {tok_a}"}).json()
    m = stats["metrics"]
    assert m["total_comments"] == 3
    assert m["successful_replies"] == 1
    assert m["failed_replies"] == 1
    assert m["pending_comments"] == 1
    assert m["reply_attempts"] == 2
    assert m["reply_success_rate"] == 50.0
    assert len(stats["charts"]["comments_over_time"]) == 1
    assert len(stats["charts"]["page_volume"]) == 1
    assert stats["charts"]["page_volume"][0]["comments"] == 3
    assert len(stats["recent_activity"]) >= 3

    # 4. Workspace B sees ONLY zeros and gets 404 when filtering by Workspace A's page_id
    b_dash = client.get("/api/v1/dashboard?range=all", headers={"Authorization": f"Bearer {tok_b}"}).json()
    assert b_dash["metrics"]["connected_pages"] == 0
    assert b_dash["metrics"]["total_comments"] == 0
    assert (
        client.get(
            f"/api/v1/dashboard?page_id={page_id}",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 404
    )

    # 5. Disable automation -> active_automations becomes 0; disconnect -> connected_pages becomes 0
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        p.automation_enabled = False
        db.commit()
    assert (
        client.get("/api/v1/dashboard?range=all", headers={"Authorization": f"Bearer {tok_a}"}).json()[
            "metrics"
        ]["active_automations"]
        == 0
    )

    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        p.is_connected = False
        p.connection_status = "disconnected"
        db.commit()
    assert (
        client.get("/api/v1/dashboard?range=all", headers={"Authorization": f"Bearer {tok_a}"}).json()[
            "metrics"
        ]["connected_pages"]
        == 0
    )

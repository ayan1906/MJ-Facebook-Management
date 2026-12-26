from datetime import datetime, timedelta, timezone
import uuid

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import (
    Comment,
    CommentReplyRule,
    CustomerContact,
    FacebookPage,
    MessengerConversation,
    MessengerMessage,
    MessengerReplyRule,
    ReplyLog,
    User,
    Workspace,
)


@pytest.fixture()
def analytics_env(monkeypatch):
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
            headers={"kid": "analytics-key"},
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

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "create_user": create_user,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_workspace_analytics_metrics_isolation_dhaka_tz_and_exports(analytics_env):
    client = analytics_env["client"]
    SessionLocal = analytics_env["SessionLocal"]
    admin = analytics_env["create_user"](role="super_admin", email="sa@mj.test", ws_name="Admin")
    ws_a = analytics_env["create_user"](role="customer_admin", email="a@shop.test", ws_name="Shop A")
    ws_b = analytics_env["create_user"](role="customer_admin", email="b@shop.test", ws_name="Shop B")

    now_utc = datetime.now(timezone.utc)
    # 18:30 UTC == 00:30 next day in Asia/Dhaka (+06:00)
    with SessionLocal() as db:
        page_a1 = FacebookPage(
            workspace_id=ws_a["workspace_id"],
            fb_page_id="fb_a1",
            name="=Shop A Page 1",  # formula-like name to verify CSV injection safety
            connection_status="connected",
            is_connected=True,
            automation_enabled=True,
        )
        page_a2 = FacebookPage(
            workspace_id=ws_a["workspace_id"],
            fb_page_id="fb_a2",
            name="Shop A Page 2",
            connection_status="connected",
            is_connected=True,
            automation_enabled=False,
        )
        page_b = FacebookPage(
            workspace_id=ws_b["workspace_id"],
            fb_page_id="fb_b1",
            name="Shop B Secret Page",
            connection_status="connected",
            is_connected=True,
            automation_enabled=True,
        )
        db.add_all([page_a1, page_a2, page_b])
        db.flush()

        # Rules
        db.add(
            CommentReplyRule(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                name="Price rule",
                keyword="price",
                reply_text="Check inbox",
                is_enabled=True,
            )
        )
        db.add(
            MessengerReplyRule(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                name="Order rule",
                keyword="order",
                reply_text="Share phone",
                is_enabled=False,
            )
        )

        # Comments for WS A (1 replied in 15s, 1 failed) + 1 for WS B
        c1 = Comment(
            workspace_id=ws_a["workspace_id"],
            facebook_page_id=page_a1.id,
            fb_comment_id="c_a1",
            sender_id="user_1",
            customer_name="Rafi",
            comment_text="price?",
            reply_status="replied",
            reply_mode="ai_reply",
            meta_reply_id="mr_1",
            received_at=now_utc - timedelta(seconds=20),
            processed_at=now_utc - timedelta(seconds=5),
            created_at=now_utc,
        )
        c2 = Comment(
            workspace_id=ws_a["workspace_id"],
            facebook_page_id=page_a2.id,
            fb_comment_id="c_a2",
            sender_id="user_2",
            customer_name="Nila",
            comment_text="details",
            reply_status="failed",
            reply_mode="auto",
            created_at=now_utc,
        )
        c_b = Comment(
            workspace_id=ws_b["workspace_id"],
            facebook_page_id=page_b.id,
            fb_comment_id="c_b1",
            sender_id="user_b",
            customer_name="Other",
            comment_text="hidden",
            reply_status="replied",
            reply_mode="ai_reply",
            meta_reply_id="mr_b",
            created_at=now_utc,
        )
        db.add_all([c1, c2, c_b])
        db.flush()

        # Messenger for WS A
        conv_a = MessengerConversation(
            workspace_id=ws_a["workspace_id"],
            facebook_page_id=page_a1.id,
            fb_thread_id="t_a1",
            psid="psid_1",
            customer_name="Rafi",
        )
        db.add(conv_a)
        db.flush()
        db.add_all([
            MessengerMessage(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                conversation_id=conv_a.id,
                meta_message_id="m_in_1",
                sender_type="customer",
                reply_mode="incoming",
                delivery_status="received",
                body="hello",
                created_at=now_utc,
            ),
            MessengerMessage(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                conversation_id=conv_a.id,
                meta_message_id="m_out_1",
                sender_type="bot",
                reply_mode="auto",
                delivery_status="sent",
                body="hi there",
                created_at=now_utc,
            ),
        ])

        # ReplyLogs for WS A
        db.add_all([
            ReplyLog(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                comment_id=c1.id,
                platform="comment",
                reply_mode="ai_reply",
                ai_provider="gemini",
                ai_model="gemini-2.5-flash",
                customer_name="Rafi",
                original_text="price?",
                generated_reply="500 BDT",
                rule_used="Price rule",
                status="replied",
                created_at=now_utc,
            ),
            ReplyLog(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                platform="messenger",
                reply_mode="auto_reply",
                customer_name="Rafi",
                original_text="hello",
                generated_reply="hi there",
                rule_used="Order rule",
                status="sent",
                created_at=now_utc,
            ),
            ReplyLog(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a2.id,
                comment_id=c2.id,
                platform="comment",
                reply_mode="auto_reply",
                customer_name="Nila",
                original_text="details",
                status="failed",
                created_at=now_utc,
            ),
            ReplyLog(
                workspace_id=ws_b["workspace_id"],
                facebook_page_id=page_b.id,
                platform="comment",
                reply_mode="ai_reply",
                customer_name="Other",
                original_text="secret",
                status="replied",
                created_at=now_utc,
            ),
        ])

        # Captured leads for WS A
        db.add(
            CustomerContact(
                workspace_id=ws_a["workspace_id"],
                facebook_page_id=page_a1.id,
                customer_name="Rafi",
                phone="01712345678",
                email="rafi@test.com",
                source_channel="messenger",
                lead_status="new",
                created_at=now_utc,
            )
        )
        db.commit()
        page_a1_id = page_a1.id
        page_b_id = page_b.id

    # Auth & Main Admin isolation
    assert client.get("/api/v1/analytics").status_code == 401
    assert client.get("/api/v1/analytics", headers=admin["headers"]).status_code == 403
    assert client.get("/api/v1/analytics/export?format=csv", headers=admin["headers"]).status_code == 403

    # WS A full report
    resp = client.get("/api/v1/analytics?range=7d&group_by=daily", headers=ws_a["headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["timezone"] == "Asia/Dhaka"
    assert body["pdf_supported"] is False
    assert body["overview"]["total_comments"] == 2
    assert body["overview"]["total_messages_incoming"] == 1
    assert body["overview"]["total_messages_outgoing"] == 1
    assert body["overview"]["total_interactions"] == 3
    assert body["overview"]["successful_replies"] == 2
    assert body["overview"]["failed_replies"] == 1
    assert body["overview"]["ai_replies"] == 1
    assert body["overview"]["auto_replies"] == 1
    assert body["overview"]["leads_captured"] == 1
    assert body["overview"]["avg_comment_response_seconds"] == 15.0
    assert body["automation"]["comment_rules_enabled"] == 1
    assert body["automation"]["messenger_rules_total"] == 1
    assert body["automation"]["messenger_rules_enabled"] == 0
    assert len(body["automation"]["ai_providers"]) == 1
    assert body["automation"]["ai_providers"][0]["provider"] == "gemini"
    assert "Shop B Secret Page" not in resp.text

    # Page filter works for own page, returns 404 for another workspace's page
    r_p1 = client.get(f"/api/v1/analytics?range=7d&page_id={page_a1_id}", headers=ws_a["headers"])
    assert r_p1.status_code == 200
    assert r_p1.json()["overview"]["total_comments"] == 1
    assert r_p1.json()["overview"]["failed_replies"] == 0
    assert client.get(f"/api/v1/analytics?range=7d&page_id={page_b_id}", headers=ws_a["headers"]).status_code == 404

    # Weekly & monthly groupings + custom range validation
    assert client.get("/api/v1/analytics?range=90d&group_by=weekly", headers=ws_a["headers"]).status_code == 200
    assert client.get("/api/v1/analytics?range=90d&group_by=monthly", headers=ws_a["headers"]).status_code == 200
    assert client.get("/api/v1/analytics?range=custom", headers=ws_a["headers"]).status_code == 400
    assert client.get("/api/v1/analytics?range=custom&date_from=2026-12-20&date_to=2026-12-10", headers=ws_a["headers"]).status_code == 400

    # CSV export neutralizes leading '=' formula injection; PDF returns 501 honestly
    r_csv = client.get("/api/v1/analytics/export?format=csv&range=7d", headers=ws_a["headers"])
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    assert "'=Shop A Page 1" in r_csv.text
    assert "Shop B Secret Page" not in r_csv.text
    assert client.get("/api/v1/analytics/export?format=pdf&range=7d", headers=ws_a["headers"]).status_code == 501


def test_dhaka_midnight_boundary_bucketing(analytics_env):
    client = analytics_env["client"]
    SessionLocal = analytics_env["SessionLocal"]
    ws = analytics_env["create_user"](role="customer_admin", email="tz@shop.test", ws_name="TZ Shop")

    # 2026-12-20 19:00 UTC == 2026-12-21 01:00 Asia/Dhaka
    late_utc = datetime(2026, 12, 20, 19, 0, 0, tzinfo=timezone.utc)
    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=ws["workspace_id"],
            fb_page_id="fb_tz",
            name="TZ Page",
            connection_status="connected",
            is_connected=True,
        )
        db.add(page)
        db.flush()
        db.add(
            Comment(
                workspace_id=ws["workspace_id"],
                facebook_page_id=page.id,
                fb_comment_id="c_tz_1",
                customer_name="User",
                comment_text="hi",
                reply_status="pending",
                created_at=late_utc,
            )
        )
        db.commit()

    # Querying only 2026-12-21 (Asia/Dhaka) MUST include the comment from 2026-12-20 19:00 UTC!
    r_21 = client.get(
        "/api/v1/analytics?range=custom&date_from=2026-12-21&date_to=2026-12-21&group_by=daily",
        headers=ws["headers"],
    )
    assert r_21.status_code == 200
    assert r_21.json()["overview"]["total_comments"] == 1
    assert r_21.json()["timeseries"][0]["bucket"] == "2026-12-21"
    assert r_21.json()["timeseries"][0]["comments"] == 1

    # Querying only 2026-12-20 (Asia/Dhaka) MUST NOT include it!
    r_20 = client.get(
        "/api/v1/analytics?range=custom&date_from=2026-12-20&date_to=2026-12-20&group_by=daily",
        headers=ws["headers"],
    )
    assert r_20.status_code == 200
    assert r_20.json()["overview"]["total_comments"] == 0

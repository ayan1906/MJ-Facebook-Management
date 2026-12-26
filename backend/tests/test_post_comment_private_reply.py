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
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.workspace import Workspace
from app.services.ai_reply_service import AIReplyResult
from app.services.comment_automation_service import (
    COMMENT_REQUIRED_PERMISSIONS,
    match_post_specific_rule,
    process_comment_event,
)


@pytest.fixture()
def post_rule_env(monkeypatch):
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
            headers={"kid": "post-rule-key"},
        )

    yield TestingSessionLocal, make_token

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def _create_ready_page(db: Session, ws_id: uuid.UUID, fb_page_id: str = "111222333") -> FacebookPage:
    page = FacebookPage(
        workspace_id=ws_id,
        fb_page_id=fb_page_id,
        name="MJ Store",
        category="Shopping",
        is_connected=True,
        connection_status="connected",
        automation_enabled=True,
        token_is_valid=True,
        encrypted_page_access_token=encrypt_token("fake-page-token"),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed", "messages"]),
        granted_permissions=json.dumps(COMMENT_REQUIRED_PERMISSIONS + ["pages_messaging"]),
    )
    db.add(page)
    db.flush()
    return page


def test_post_specific_private_reply_and_normal_ai_fallback(post_rule_env, monkeypatch):
    SessionLocal, _make_token = post_rule_env
    sent_dms: list[tuple[str, str]] = []
    sent_public: list[tuple[str, str]] = []

    def fake_private_reply(fb_page_id, token, comment_id, message):
        sent_dms.append((comment_id, message))
        return {"message_id": f"m_{comment_id}", "recipient_id": "psid_1"}

    def fake_public_reply(comment_id, token, message):
        sent_public.append((comment_id, message))
        return {"id": f"r_{comment_id}"}

    def fake_ai_reply(*args, **kwargs):
        return AIReplyResult(
            ok=True,
            text="এই পোস্টের ডিটেইলস আমাদের কাছে আছে ভাইয়া!",
            provider="openai",
            model="gpt-4o-mini",
        )

    monkeypatch.setattr(
        "app.services.comment_automation_service.send_private_reply_for_comment",
        fake_private_reply,
    )
    monkeypatch.setattr(
        "app.services.comment_automation_service.reply_to_comment",
        fake_public_reply,
    )
    monkeypatch.setattr(
        "app.services.comment_automation_service.generate_ai_reply_for_channel",
        fake_ai_reply,
    )
    monkeypatch.setattr(
        "app.services.comment_automation_service.fetch_post_context",
        lambda post_id, tok: {"post_text": "Red hoodie 1200 BDT"},
    )

    with SessionLocal() as db:
        ws = Workspace(name="Post WS", slug="post-ws", status="active")
        db.add(ws)
        db.flush()
        page = _create_ready_page(db, ws.id)
        db.add(ReplySetting(workspace_id=ws.id, comment_reply_mode="ai_reply", comment_auto_reply=False))

        # Post A: keyword rule beats catch-all 'any' rule at same priority
        db.add(
            CommentReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                fb_post_id="post_A",
                name="Post A Any -> Inbox",
                match_type="any",
                keyword="*",
                action_type="private_reply",
                reply_text="",
                private_reply_text="Thanks for commenting on Post A!",
                priority=100,
                is_enabled=True,
            )
        )
        db.add(
            CommentReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                fb_post_id="post_A",
                name="Post A Price -> Inbox",
                match_type="keyword",
                keyword="price, dam",
                action_type="private_reply",
                reply_text="",
                private_reply_text="Price is 1200 BDT! Reply here to order.",
                priority=100,
                is_enabled=True,
            )
        )
        # Post B: BOTH (Inbox DM + blank public reply -> falls through to post-aware AI public reply!)
        db.add(
            CommentReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                fb_post_id="post_B",
                name="Post B Both",
                match_type="any",
                keyword="*",
                action_type="both",
                reply_text="",
                private_reply_text="Check inbox for catalog PDF!",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

        # 1. Keyword beats 'any' on Post A
        matched = match_post_specific_rule(db, ws.id, page.id, "post_A", "ভাই dam কত?")
        assert matched is not None
        assert matched.name == "Post A Price -> Inbox"

        c1 = process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "add",
                "fb_comment_id": "c_postA_price",
                "fb_post_id": "post_A",
                "sender_id": "user_1",
                "sender_name": "Rafiq",
                "message": "dam koto vai?",
            },
            enrich_from_meta=False,
        )
        assert c1.reply_status == "replied"
        assert c1.private_reply_status == "sent"
        assert c1.private_reply_id == "m_c_postA_price"
        assert sent_dms == [("c_postA_price", "Price is 1200 BDT! Reply here to order.")]
        assert sent_public == []

        # Duplicate comment does NOT re-send DM
        process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "add",
                "fb_comment_id": "c_postA_price",
                "fb_post_id": "post_A",
                "sender_id": "user_1",
                "sender_name": "Rafiq",
                "message": "dam koto vai?",
            },
            enrich_from_meta=False,
        )
        assert len(sent_dms) == 1

        # 2. Post A non-keyword comment triggers 'any' rule
        c2 = process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "add",
                "fb_comment_id": "c_postA_any",
                "fb_post_id": "post_A",
                "sender_id": "user_2",
                "sender_name": "Karim",
                "message": "nice!",
            },
            enrich_from_meta=False,
        )
        assert c2.private_reply_status == "sent"
        assert sent_dms[-1] == ("c_postA_any", "Thanks for commenting on Post A!")

        # 3. Post B 'both' sends Inbox DM AND AI post-aware public reply
        c3 = process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "add",
                "fb_comment_id": "c_postB_both",
                "fb_post_id": "post_B",
                "sender_id": "user_3",
                "sender_name": "Nadia",
                "message": "details please",
            },
            enrich_from_meta=True,
        )
        assert c3.private_reply_status == "sent"
        assert c3.reply_status == "replied"
        assert c3.reply_mode == "ai_reply"
        assert sent_dms[-1] == ("c_postB_both", "Check inbox for catalog PDF!")
        assert sent_public[-1] == ("c_postB_both", "এই পোস্টের ডিটেইলস আমাদের কাছে আছে ভাইয়া!")

        # 4. Normal post C (no post-specific rule) uses normal post-aware AI reply only
        dm_count_before = len(sent_dms)
        c4 = process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "add",
                "fb_comment_id": "c_postC_normal",
                "fb_post_id": "post_C",
                "sender_id": "user_4",
                "sender_name": "Tanim",
                "message": "available?",
            },
            enrich_from_meta=True,
        )
        assert len(sent_dms) == dm_count_before
        assert c4.private_reply_status is None
        assert c4.reply_status == "replied"
        assert c4.reply_mode == "ai_reply"

        dm_logs = db.scalars(
            select(ReplyLog).where(ReplyLog.reply_mode == "private_reply")
        ).all()
        assert len(dm_logs) == 3


def test_rules_api_validation_and_page_posts_isolation(post_rule_env, monkeypatch):
    SessionLocal, make_token = post_rule_env
    client = TestClient(app)

    headers_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'owner_a@mj.example')}"}
    headers_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'owner_b@mj.example')}"}

    me_a = client.get("/api/v1/auth/me", headers=headers_a).json()
    client.get("/api/v1/auth/me", headers=headers_b)
    ws_a_id = uuid.UUID(me_a["workspace"]["id"])

    with SessionLocal() as db:
        page_a = _create_ready_page(db, ws_a_id, fb_page_id="999888777")
        db.commit()
        page_a_id = str(page_a.id)

    monkeypatch.setattr(
        "app.api.v1.pages.fetch_page_posts",
        lambda fb_page_id, tok, limit=25: [
            {"id": f"{fb_page_id}_1", "message": "Offer post 1", "created_time": "2026-12-26T10:00:00+0000", "permalink_url": None}
        ],
    )

    # Validation: missing private_reply_text
    bad_dm = client.post(
        "/api/v1/settings/rules",
        json={
            "name": "Bad DM",
            "match_type": "any",
            "action_type": "private_reply",
            "fb_post_id": "999888777_1",
        },
        headers=headers_a,
    )
    assert bad_dm.status_code == 400

    # Validation: missing keyword for match_type=keyword
    bad_kw = client.post(
        "/api/v1/settings/rules",
        json={
            "name": "Bad KW",
            "match_type": "keyword",
            "action_type": "private_reply",
            "private_reply_text": "hi",
        },
        headers=headers_a,
    )
    assert bad_kw.status_code == 400

    # Valid post-specific 'any' -> 'private_reply' rule
    ok = client.post(
        "/api/v1/settings/rules",
        json={
            "name": "Offer Post DM",
            "match_type": "any",
            "action_type": "private_reply",
            "private_reply_text": "Check your inbox!",
            "fb_post_id": "999888777_1",
            "post_title": "Offer post 1",
            "facebook_page_id": page_a_id,
        },
        headers=headers_a,
    )
    assert ok.status_code == 201
    created = ok.json()
    assert created["fb_post_id"] == "999888777_1"
    assert created["match_type"] == "any"
    assert created["action_type"] == "private_reply"
    assert created["private_reply_text"] == "Check your inbox!"

    # Page posts endpoint works for owner, forbidden for other workspace
    r_posts = client.get(f"/api/v1/pages/{page_a_id}/posts", headers=headers_a)
    assert r_posts.status_code == 200
    assert r_posts.json()["items"][0]["id"] == "999888777_1"

    assert client.get(f"/api/v1/pages/{page_a_id}/posts", headers=headers_b).status_code == 403

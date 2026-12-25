from datetime import datetime, timedelta, timezone
import hashlib
import hmac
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
from app.integrations.meta_graph import MetaGraphError
from app.main import app
from app.models.comment import Comment
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.webhook_event import MetaWebhookEvent
from app.models.workspace import Workspace
from app.services.comment_automation_service import (
    parse_page_feed_comment_events,
    process_comment_event,
)


def _sign_body(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _make_feed_payload(page_id: str, comment_id: str, message: str, *, verb: str = "add", sender_id: str = "cust_1", sender_name: str = "Rahim"):
    return {
        "object": "page",
        "entry": [
            {
                "id": page_id,
                "time": 1798000000,
                "changes": [
                    {
                        "field": "feed",
                        "value": {
                            "item": "comment",
                            "verb": verb,
                            "comment_id": comment_id,
                            "post_id": f"{page_id}_post_1",
                            "message": message,
                            "from": {"id": sender_id, "name": sender_name},
                            "created_time": 1798000000,
                        },
                    }
                ],
            }
        ],
    }


@pytest.fixture()
def comment_env(monkeypatch):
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
    monkeypatch.setattr("app.services.comment_automation_service.SessionLocal", TestingSessionLocal)

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    settings = get_settings()
    supabase_url = settings.supabase_url.rstrip("/") or "https://example.supabase.co"
    issuer = f"{supabase_url}/auth/v1"
    monkeypatch.setattr(settings, "supabase_url", supabase_url)
    monkeypatch.setattr(settings, "meta_app_id", "test-app-123")
    monkeypatch.setattr(settings, "meta_app_secret", "test-app-secret-xyz")
    monkeypatch.setattr(settings, "meta_webhook_verify_token", "verify-tok-123")
    monkeypatch.setattr(settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)
    monkeypatch.setattr(settings, "meta_comment_sync_enabled", False)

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
            headers={"kid": "k1"},
        )

    yield TestingSessionLocal, make_token, settings

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def _seed_ready_page(db: Session, workspace_id: uuid.UUID, fb_page_id: str = "PAGE_100") -> FacebookPage:
    now = datetime.now(timezone.utc)
    full_perms = [
        "pages_show_list",
        "pages_read_engagement",
        "pages_read_user_content",
        "pages_manage_engagement",
        "pages_messaging",
        "pages_manage_metadata",
    ]
    page = FacebookPage(
        workspace_id=workspace_id,
        fb_page_id=fb_page_id,
        name="MJ Demo Store",
        encrypted_page_access_token=encrypt_token("SECRET_PAGE_TOKEN"),
        connection_status="connected",
        is_connected=True,
        automation_enabled=True,
        token_is_valid=True,
        granted_permissions=json.dumps(full_perms),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed"]),
        connected_at=now,
        webhook_subscribed_at=now,
    )
    db.add(page)
    db.flush()
    return page


def test_webhook_verification_and_signature_validation(monkeypatch, comment_env):
    SessionLocal, _make_token, settings = comment_env
    client = TestClient(app)

    # Valid verification handshake
    ok = client.get(
        "/api/v1/webhooks/meta",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-tok-123", "hub.challenge": "CHALLENGE_42"},
    )
    assert ok.status_code == 200
    assert ok.text == "CHALLENGE_42"

    # Invalid verify token rejected
    bad = client.get(
        "/api/v1/webhooks/meta",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "X"},
    )
    assert bad.status_code == 403

    # Invalid signature rejected
    body = json.dumps(_make_feed_payload("PAGE_100", "C_1", "price?")).encode("utf-8")
    bad_sig = client.post(
        "/api/v1/webhooks/meta",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=deadbeef"},
    )
    assert bad_sig.status_code == 403

    # Valid signature accepted and deduplicated on replay
    monkeypatch.setattr(
        "app.services.comment_automation_service.reply_to_comment",
        lambda _cid, _tok, _msg: {"id": "REPLY_1"},
    )
    sig = _sign_body(settings.meta_app_secret, body)
    first = client.post(
        "/api/v1/webhooks/meta",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )
    assert first.status_code == 200
    assert first.json()["accepted"] == 1

    second = client.post(
        "/api/v1/webhooks/meta",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )
    assert second.status_code == 200
    assert second.json()["accepted"] == 0
    assert second.json()["duplicates"] == 1

    with SessionLocal() as db:
        assert len(db.scalars(select(MetaWebhookEvent)).all()) == 1


def test_comment_rules_default_exclusions_and_isolation(monkeypatch, comment_env):
    SessionLocal, make_token, _settings = comment_env
    client = TestClient(app)

    tok_a = make_token(str(uuid.uuid4()), "owner_a@mj.test")
    tok_b = make_token(str(uuid.uuid4()), "owner_b@mj.test")

    # Sync both users/workspaces via /auth/me
    me_a = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_a}"}).json()
    client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_b}"})
    ws_a_id = uuid.UUID(me_a["workspace"]["id"])

    with SessionLocal() as db:
        page_a = _seed_ready_page(db, ws_a_id, "PAGE_A")
        page_a_id = str(page_a.id)
        setting = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == ws_a_id))
        setting.comment_auto_reply = True
        setting.default_comment_reply = "Thanks for commenting! We will reply shortly."
        db.commit()

    # Create keyword rules via API (priority order + case-insensitive)
    r1 = client.post(
        "/api/v1/settings/rules",
        json={"name": "Price Low", "keyword": "price", "reply_text": "Low priority price reply", "priority": 10},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    r2 = client.post(
        "/api/v1/settings/rules",
        json={"name": "Price High", "keyword": "price", "reply_text": "Please inbox us for pricing details.", "priority": 200},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert r1.status_code == 201 and r2.status_code == 201

    sent_replies = []

    def fake_reply(cid, _tok, msg):
        sent_replies.append((cid, msg))
        return {"id": f"META_REPLY_{cid}"}

    monkeypatch.setattr("app.services.comment_automation_service.reply_to_comment", fake_reply)

    with SessionLocal() as db:
        # 1. Keyword match (case-insensitive, picks priority 200)
        evs = parse_page_feed_comment_events(_make_feed_payload("PAGE_A", "C_PRICE", "What is the PRICE?"))
        c1 = process_comment_event(db, evs[0])
        assert c1.reply_status == "replied"
        assert c1.reply_text == "Please inbox us for pricing details."
        assert c1.matched_rule_name == "Price High"
        assert c1.meta_reply_id == "META_REPLY_C_PRICE"
        c1_id = str(c1.id)

        # 2. Duplicate comment is never replied to twice
        c1_dup = process_comment_event(db, evs[0])
        assert c1_dup.id == c1.id
        assert len(sent_replies) == 1

        # 3. Own Page comment ignored
        own_ev = parse_page_feed_comment_events(
            _make_feed_payload("PAGE_A", "C_OWN", "price from page", sender_id="PAGE_A", sender_name="MJ Demo Store")
        )[0]
        c_own = process_comment_event(db, own_ev)
        assert c_own.reply_status == "skipped"

        # 4. Our own automated reply ID ignored (no loop)
        loop_ev = parse_page_feed_comment_events(
            _make_feed_payload("PAGE_A", "META_REPLY_C_PRICE", "Please inbox us for pricing details.")
        )[0]
        assert process_comment_event(db, loop_ev) is None

        # 5. Unknown page ignored safely
        unk_ev = parse_page_feed_comment_events(
            _make_feed_payload("PAGE_UNKNOWN", "C_UNK", "price?")
        )[0]
        assert process_comment_event(db, unk_ev) is None

        # 6. Default reply fallback
        def_ev = parse_page_feed_comment_events(
            _make_feed_payload("PAGE_A", "C_DEF", "Nice post!")
        )[0]
        c_def = process_comment_event(db, def_ev)
        assert c_def.reply_status == "replied"
        assert c_def.matched_rule_name == "Default Reply"

        # 7. Edit updates text without re-replying; remove marks deleted
        edit_ev = parse_page_feed_comment_events(
            _make_feed_payload("PAGE_A", "C_PRICE", "Edited PRICE message", verb="edited")
        )[0]
        c_edited = process_comment_event(db, edit_ev)
        assert c_edited.comment_text == "Edited PRICE message"
        assert len(sent_replies) == 2

        rem_ev = parse_page_feed_comment_events(
            _make_feed_payload("PAGE_A", "C_DEF", "", verb="remove")
        )[0]
        c_rem = process_comment_event(db, rem_ev)
        assert c_rem.is_deleted is True

    # Workspace isolation: Customer B sees 0 comments, 0 rules, 0 logs, gets 403 on Customer A's comment
    assert client.get("/api/v1/comments", headers={"Authorization": f"Bearer {tok_b}"}).json()["total"] == 0
    assert len(client.get("/api/v1/settings/rules", headers={"Authorization": f"Bearer {tok_b}"}).json()["items"]) == 0
    assert client.get("/api/v1/logs", headers={"Authorization": f"Bearer {tok_b}"}).json()["total"] == 0
    assert (
        client.post(
            f"/api/v1/comments/{c1_id}/retry",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 403
    )

    # Automation toggle blocked when webhook not subscribed
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == uuid.UUID(page_a_id)))
        p.automation_enabled = False
        p.webhook_subscribed = False
        db.commit()

    blocked = client.patch(
        f"/api/v1/pages/{page_a_id}/automation",
        json={"automation_enabled": True},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert blocked.status_code == 400
    assert "webhook" in blocked.json()["detail"].lower()


def test_reply_errors_rate_limit_retry_permission_and_token_invalidation(monkeypatch, comment_env):
    SessionLocal, make_token, _settings = comment_env
    client = TestClient(app)
    tok_a = make_token(str(uuid.uuid4()), "err_a@mj.test")
    me_a = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_a}"}).json()
    ws_a_id = uuid.UUID(me_a["workspace"]["id"])

    with SessionLocal() as db:
        page = _seed_ready_page(db, ws_a_id, "PAGE_ERR")
        page_id = page.id
        setting = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == ws_a_id))
        setting.default_comment_reply = "Hello!"
        db.commit()

    # 1. Rate limit / temporary failure increments retry_count and logs failure
    def raise_rate_limit(_cid, _tok, _msg):
        raise MetaGraphError("Rate limit", code=4, category="temporary_error")

    monkeypatch.setattr("app.services.comment_automation_service.reply_to_comment", raise_rate_limit)
    with SessionLocal() as db:
        ev = parse_page_feed_comment_events(_make_feed_payload("PAGE_ERR", "C_RL", "hi"))[0]
        c_rl = process_comment_event(db, ev)
        assert c_rl.reply_status == "failed"
        assert c_rl.retry_count == 1
        c_rl_id = str(c_rl.id)
        logs = db.scalars(select(ReplyLog).where(ReplyLog.comment_id == c_rl.id)).all()
        assert len(logs) == 1 and logs[0].status == "failed"

    # Manual retry succeeds when Meta recovers
    monkeypatch.setattr(
        "app.services.comment_automation_service.reply_to_comment",
        lambda _cid, _tok, _msg: {"id": "META_RL_OK"},
    )
    retry_res = client.post(
        f"/api/v1/comments/{c_rl_id}/retry",
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["reply_status"] == "replied"
    assert retry_res.json()["meta_reply_id"] == "META_RL_OK"

    # 2. Permission failure disables automation and marks permission_missing
    def raise_perm(_cid, _tok, _msg):
        raise MetaGraphError("Missing pages_manage_engagement", code=200, category="permission_missing")

    monkeypatch.setattr("app.services.comment_automation_service.reply_to_comment", raise_perm)
    with SessionLocal() as db:
        ev2 = parse_page_feed_comment_events(_make_feed_payload("PAGE_ERR", "C_PERM", "hi2"))[0]
        c_perm = process_comment_event(db, ev2)
        assert c_perm.reply_status == "failed"
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        assert p.connection_status == "permission_missing"
        assert p.automation_enabled is False

    # 3. Token invalidation disables automation and marks needs_reauthorization
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        p.connection_status = "connected"
        p.automation_enabled = True
        db.commit()

    def raise_reauth(_cid, _tok, _msg):
        raise MetaGraphError("Token revoked", code=190, category="needs_reauth", is_auth_error=True)

    monkeypatch.setattr("app.services.comment_automation_service.reply_to_comment", raise_reauth)
    with SessionLocal() as db:
        ev3 = parse_page_feed_comment_events(_make_feed_payload("PAGE_ERR", "C_TOK", "hi3"))[0]
        c_tok = process_comment_event(db, ev3)
        assert c_tok.reply_status == "failed"
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        assert p.connection_status == "needs_reauthorization"
        assert p.token_is_valid is False
        assert p.automation_enabled is False


def test_webhook_batch_duplicate_savepoint_and_variant_payloads(monkeypatch, comment_env):
    SessionLocal, _make_token, settings = comment_env
    client = TestClient(app)

    # Variant payload: nested post.id, fallback value.id, string epoch created_time
    variant = {
        "object": "Page",
        "entry": [
            {
                "id": "PAGE_BATCH",
                "changes": [
                    {
                        "field": "FEED",
                        "value": {
                            "item": "COMMENT",
                            "verb": "add",
                            "id": "VAR_C1",
                            "post": {"id": "PAGE_BATCH_P1"},
                            "message": "  PRICE??  ",
                            "created_time": "1798000001",
                        },
                    },
                    # Exact duplicate inside the same batch
                    {
                        "field": "FEED",
                        "value": {
                            "item": "COMMENT",
                            "verb": "add",
                            "id": "VAR_C1",
                            "post": {"id": "PAGE_BATCH_P1"},
                            "message": "  PRICE??  ",
                            "created_time": "1798000001",
                        },
                    },
                ],
            }
        ],
    }

    parsed = parse_page_feed_comment_events(variant)
    assert len(parsed) == 2
    assert parsed[0]["fb_comment_id"] == "VAR_C1"
    assert parsed[0]["fb_post_id"] == "PAGE_BATCH_P1"
    assert parsed[0]["comment_created_at"] is not None

    monkeypatch.setattr(
        "app.services.comment_automation_service.process_comment_event",
        lambda _db, _ev: None,
    )
    body = json.dumps(variant).encode("utf-8")
    sig = _sign_body(settings.meta_app_secret, body)
    res = client.post(
        "/api/v1/webhooks/meta",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )
    assert res.status_code == 200
    assert res.json()["accepted"] == 1
    assert res.json()["duplicates"] == 1

    # Savepoint preserved the first event even though the second hit IntegrityError
    with SessionLocal() as db:
        rows = db.scalars(select(MetaWebhookEvent)).all()
        assert len(rows) == 1
        assert rows[0].fb_page_id == "PAGE_BATCH"


def test_graph_api_comment_sync_auto_reply_dedup_and_isolation(monkeypatch, comment_env):
    SessionLocal, make_token, _settings = comment_env
    client = TestClient(app)

    tok_a = make_token(str(uuid.uuid4()), "sync_a@mj.test")
    tok_b = make_token(str(uuid.uuid4()), "sync_b@mj.test")
    me_a = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_a}"}).json()
    client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok_b}"})
    ws_a_id = uuid.UUID(me_a["workspace"]["id"])

    with SessionLocal() as db:
        page_a = _seed_ready_page(db, ws_a_id, "PAGE_SYNC")
        page_a_id = str(page_a.id)
        db.add(
            CommentReplyRule(
                workspace_id=ws_a_id,
                facebook_page_id=page_a.id,
                name="For price",
                keyword="price",
                reply_text="Please inbox us for price!",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

    monkeypatch.setattr(
        "app.services.comment_automation_service.fetch_page_recent_comments",
        lambda _pid, _tok, **_kw: [
            {
                "fb_page_id": "PAGE_SYNC",
                "field": "feed",
                "verb": "add",
                "fb_comment_id": "SYNC_C1",
                "fb_post_id": "PAGE_SYNC_POST_1",
                "parent_comment_id": None,
                "sender_id": "TESTER_1",
                "sender_name": "Tester",
                "message": "price?",
                "comment_created_at": datetime.now(timezone.utc),
            },
            {
                "fb_page_id": "PAGE_SYNC",
                "field": "feed",
                "verb": "add",
                "fb_comment_id": "SYNC_C_OWN",
                "fb_post_id": "PAGE_SYNC_POST_1",
                "parent_comment_id": None,
                "sender_id": "PAGE_SYNC",
                "sender_name": "MJ Demo Store",
                "message": "price from page",
                "comment_created_at": datetime.now(timezone.utc),
            },
        ],
    )
    replies_sent = []
    monkeypatch.setattr(
        "app.services.comment_automation_service.reply_to_comment",
        lambda cid, _tok, msg: (replies_sent.append((cid, msg)) or {"id": f"R_{cid}"}),
    )

    # First sync adds both, replies to SYNC_C1, skips own Page comment
    r1 = client.post("/api/v1/comments/sync", headers={"Authorization": f"Bearer {tok_a}"})
    assert r1.status_code == 200
    j1 = r1.json()
    assert j1["fetched"] == 2
    assert j1["new_comments"] == 2
    assert j1["replied"] == 1
    assert j1["skipped"] == 1
    assert len(replies_sent) == 1

    # Second sync sees both already stored -> 0 new, 0 duplicate replies
    r2 = client.post("/api/v1/comments/sync", headers={"Authorization": f"Bearer {tok_a}"})
    assert r2.status_code == 200
    assert r2.json()["new_comments"] == 0
    assert len(replies_sent) == 1

    # Cross-workspace isolation: Customer B cannot sync Customer A's page
    assert (
        client.post(
            f"/api/v1/comments/sync?page_id={page_a_id}",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 404
    )

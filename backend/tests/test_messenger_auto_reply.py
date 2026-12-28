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
from app.integrations.meta_graph import MetaGraphError, _classify_meta_error
from app.main import app
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.webhook_event import MetaWebhookEvent
from app.models.workspace import Workspace
from app.services.comment_automation_service import parse_page_feed_comment_events
from app.services.messenger_automation_service import (
    is_within_messaging_window,
    parse_page_messaging_events,
    process_messenger_event,
)


def _sign_body(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _make_messaging_payload(
    page_id: str,
    psid: str,
    *,
    mid: str = "m_mid_1",
    text: str = "price please",
    is_echo: bool = False,
    timestamp_ms: int | None = None,
    postback: dict | None = None,
    attachments: list | None = None,
    read_watermark: int | None = None,
    delivery_watermark: int | None = None,
):
    ts = timestamp_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
    event: dict = {
        "sender": {"id": page_id if is_echo else psid},
        "recipient": {"id": psid if is_echo else page_id},
        "timestamp": ts,
    }
    if postback is not None:
        event["postback"] = postback
    elif read_watermark is not None:
        event["read"] = {"watermark": read_watermark}
    elif delivery_watermark is not None:
        event["delivery"] = {"watermark": delivery_watermark}
    else:
        msg: dict = {"mid": mid, "text": text}
        if is_echo:
            msg["is_echo"] = True
        if attachments is not None:
            msg["attachments"] = attachments
        event["message"] = msg

    return {
        "object": "page",
        "entry": [{"id": page_id, "time": ts, "messaging": [event]}],
    }


@pytest.fixture()
def messenger_env(monkeypatch):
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
    monkeypatch.setattr("app.services.messenger_automation_service.SessionLocal", TestingSessionLocal)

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


def _seed_messenger_page(
    db: Session,
    workspace_id: uuid.UUID,
    fb_page_id: str = "PAGE_MSG_1",
    *,
    messenger_enabled: bool = True,
) -> FacebookPage:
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
        name="MJ Messenger Store",
        encrypted_page_access_token=encrypt_token("SECRET_MESSENGER_PAGE_TOKEN"),
        connection_status="connected",
        is_connected=True,
        automation_enabled=True,
        messenger_automation_enabled=messenger_enabled,
        token_is_valid=True,
        granted_permissions=json.dumps(full_perms),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed", "messages", "messaging_postbacks"]),
        webhook_subscribed_at=now,
        connected_at=now,
    )
    db.add(page)
    db.flush()
    return page


def test_parse_messaging_echo_postback_and_channel_separation():
    # Incoming message
    incoming = _make_messaging_payload("PAGE_1", "PSID_1", mid="mid_1", text="hello")
    parsed = parse_page_messaging_events(incoming)
    assert len(parsed) == 1
    assert parsed[0]["verb"] == "message"
    assert parsed[0]["psid"] == "PSID_1"
    assert parsed[0]["meta_message_id"] == "mid_1"
    assert parse_page_feed_comment_events(incoming) == []

    # Echo message generated by the Page itself MUST be ignored
    echo = _make_messaging_payload("PAGE_1", "PSID_1", mid="mid_echo", text="hi", is_echo=True)
    assert parse_page_messaging_events(echo) == []

    # Postback payload
    pb = _make_messaging_payload(
        "PAGE_1",
        "PSID_1",
        postback={"payload": "GET_STARTED", "title": "Get Started", "mid": "mid_pb_1"},
    )
    pb_events = parse_page_messaging_events(pb)
    assert len(pb_events) == 1
    assert pb_events[0]["verb"] == "postback"
    assert pb_events[0]["postback_payload"] == "GET_STARTED"

    # Read & delivery receipts
    rd = _make_messaging_payload("PAGE_1", "PSID_1", read_watermark=1798000001000)
    assert parse_page_messaging_events(rd)[0]["verb"] == "read"
    dl = _make_messaging_payload("PAGE_1", "PSID_1", delivery_watermark=1798000002000)
    assert parse_page_messaging_events(dl)[0]["verb"] == "delivery"

    # Feed comment payload MUST be ignored by Messenger parser
    feed_payload = {
        "object": "page",
        "entry": [
            {
                "id": "PAGE_1",
                "changes": [
                    {
                        "field": "feed",
                        "value": {"item": "comment", "verb": "add", "comment_id": "c_1", "message": "price"},
                    }
                ],
            }
        ],
    }
    assert parse_page_messaging_events(feed_payload) == []
    assert len(parse_page_feed_comment_events(feed_payload)) == 1


def test_messenger_webhook_dispatch_persistence_rule_match_and_dedup(messenger_env, monkeypatch):
    SessionLocal, _make_token, settings = messenger_env
    sent_calls = []

    def fake_send(fb_page_id, token, psid, text):
        sent_calls.append((fb_page_id, token, psid, text))
        return {"message_id": f"out_{len(sent_calls)}", "recipient_id": psid}

    monkeypatch.setattr("app.services.messenger_automation_service.send_messenger_message", fake_send)
    monkeypatch.setattr(
        "app.services.messenger_automation_service.fetch_messenger_user_profile",
        lambda _psid, _tok: {"name": "Ayan Customer"},
    )

    with SessionLocal() as db:
        ws = Workspace(name="WS Alpha", slug="ws-alpha")
        db.add(ws)
        db.flush()
        page = _seed_messenger_page(db, ws.id, "PAGE_MSG_1")
        db.add(ReplySetting(workspace_id=ws.id, comment_auto_reply=False, messenger_auto_reply=True))
        db.add(
            MessengerReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                name="Low priority general",
                keyword="price",
                reply_text="General price reply",
                match_type="contains",
                priority=50,
                is_enabled=True,
            )
        )
        db.add(
            MessengerReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                name="High priority VIP",
                keyword="price",
                reply_text="VIP pricing is 500 BDT!",
                match_type="contains",
                priority=200,
                is_enabled=True,
            )
        )
        db.commit()

    payload = _make_messaging_payload("PAGE_MSG_1", "PSID_100", mid="mid_dup_1", text="PRICE please?")
    raw = json.dumps(payload).encode("utf-8")
    sig = _sign_body(settings.meta_app_secret, raw)

    client = TestClient(app)
    r1 = client.post(
        "/api/v1/webhooks/meta",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )
    assert r1.status_code == 200
    assert r1.json()["accepted"] == 1

    # Duplicate webhook delivery must be ignored idempotently
    r2 = client.post(
        "/api/v1/webhooks/meta",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    )
    assert r2.status_code == 200
    assert r2.json()["accepted"] == 0
    assert r2.json()["duplicates"] == 1

    assert len(sent_calls) == 1
    assert sent_calls[0][0] == "PAGE_MSG_1"
    assert sent_calls[0][1] == "SECRET_MESSENGER_PAGE_TOKEN"
    assert sent_calls[0][2] == "PSID_100"
    assert sent_calls[0][3] == "VIP pricing is 500 BDT!"

    with SessionLocal() as db:
        convs = db.scalars(select(MessengerConversation)).all()
        assert len(convs) == 1
        assert convs[0].customer_name == "Ayan Customer"
        assert convs[0].status == "replied"
        assert convs[0].unread_count == 1
        msgs = db.scalars(select(MessengerMessage)).all()
        assert len(msgs) == 2  # 1 incoming + 1 outgoing auto reply
        logs = db.scalars(select(ReplyLog)).all()
        assert len(logs) == 1
        assert logs[0].platform == "messenger"
        assert logs[0].status == "replied"
        assert logs[0].rule_used == "High priority VIP"
        ev = db.scalar(select(MetaWebhookEvent))
        assert ev.status == "processed"


def test_messenger_default_reply_postback_and_unknown_page(messenger_env, monkeypatch):
    SessionLocal, _make_token, _settings = messenger_env
    sent = []
    monkeypatch.setattr(
        "app.services.messenger_automation_service.send_messenger_message",
        lambda pid, _tok, psid, text: (sent.append((pid, psid, text)) or {"message_id": f"m_{len(sent)}"}),
    )

    with SessionLocal() as db:
        ws = Workspace(name="WS Default", slug="ws-default")
        db.add(ws)
        db.flush()
        page = _seed_messenger_page(db, ws.id, "PAGE_DEF")
        db.add(
            ReplySetting(
                workspace_id=ws.id,
                comment_auto_reply=False,
                messenger_auto_reply=True,
                default_messenger_reply="Thanks for messaging us! We will reply shortly.",
            )
        )
        db.add(
            MessengerReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                name="Get Started",
                keyword="START_CHAT",
                reply_text="Welcome! How can we help?",
                match_type="postback",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

        # Unknown page must be ignored
        unknown = process_messenger_event(
            db,
            {
                "fb_page_id": "UNKNOWN_PAGE",
                "verb": "message",
                "psid": "PSID_X",
                "meta_message_id": "m_u1",
                "text": "hi",
            },
            enrich_profile=False,
        )
        assert unknown is None

        # Postback matches exact postback rule
        process_messenger_event(
            db,
            {
                "fb_page_id": "PAGE_DEF",
                "verb": "postback",
                "psid": "PSID_1",
                "meta_message_id": "m_pb1",
                "message_type": "postback",
                "text": "Get Started",
                "postback_payload": "START_CHAT",
            },
            enrich_profile=False,
        )
        # Unmatched text falls back to default Messenger reply
        process_messenger_event(
            db,
            {
                "fb_page_id": "PAGE_DEF",
                "verb": "message",
                "psid": "PSID_2",
                "meta_message_id": "m_txt2",
                "message_type": "text",
                "text": "random greeting",
            },
            enrich_profile=False,
        )

    assert len(sent) == 2
    assert sent[0][2] == "Welcome! How can we help?"
    assert sent[1][2] == "Thanks for messaging us! We will reply shortly."


def test_messenger_24h_window_and_error_classification(messenger_env, monkeypatch):
    SessionLocal, make_token, _settings = messenger_env

    # Meta code=10 + subcode=2018278 MUST classify as outside_window (not permission_missing!)
    cat, is_auth = _classify_meta_error(400, 10, 2018278)
    assert cat == "outside_window"
    assert is_auth is False

    # Simulate Meta returning outside_window error on send
    def fail_window(_pid, _tok, _psid, _text):
        raise MetaGraphError(
            "Outside allowed window",
            code=10,
            subcode=2018278,
            category="outside_window",
            is_auth_error=False,
        )

    monkeypatch.setattr("app.services.messenger_automation_service.send_messenger_message", fail_window)

    with SessionLocal() as db:
        ws = Workspace(name="WS Win", slug="ws-win")
        db.add(ws)
        db.flush()
        page = _seed_messenger_page(db, ws.id, "PAGE_WIN")
        db.add(
            ReplySetting(
                workspace_id=ws.id,
                messenger_auto_reply=True,
                default_messenger_reply="Auto reply",
            )
        )
        old_conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id="PAGE_WIN:OLD_PSID",
            psid="OLD_PSID",
            customer_name="Old Customer",
            status="waiting",
            last_customer_message_at=datetime.now(timezone.utc) - timedelta(hours=26),
        )
        db.add(old_conv)
        db.commit()
        old_conv_id = str(old_conv.id)
        assert is_within_messaging_window(old_conv) is False

        # Inbound recent message triggers Meta error 10/2018278 -> must NOT disable Page
        process_messenger_event(
            db,
            {
                "fb_page_id": "PAGE_WIN",
                "verb": "message",
                "psid": "RECENT_PSID",
                "meta_message_id": "m_recent_1",
                "text": "hi",
            },
            enrich_profile=False,
        )
        db.refresh(page)
        assert page.connection_status == "connected"
        assert page.messenger_automation_enabled is True

    # Create user in WS Win for API manual reply check
    token = make_token(str(uuid.uuid4()), "win@example.com")
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    user_ws_id = uuid.UUID(me.json()["workspace"]["id"])
    with SessionLocal() as db:
        c = db.scalar(select(MessengerConversation).where(MessengerConversation.id == uuid.UUID(old_conv_id)))
        p = db.scalar(select(FacebookPage).where(FacebookPage.fb_page_id == "PAGE_WIN"))
        c.workspace_id = user_ws_id
        p.workspace_id = user_ws_id
        db.commit()

    resp = client.post(
        f"/api/v1/messenger/conversations/{old_conv_id}/reply",
        json={"message": "Trying late reply"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert "24-hour" in resp.json()["detail"]


def test_messenger_workspace_isolation_and_real_alerts(messenger_env, monkeypatch):
    SessionLocal, make_token, _settings = messenger_env
    client = TestClient(app)

    tok_a = make_token(str(uuid.uuid4()), "owner_a@example.com")
    tok_b = make_token(str(uuid.uuid4()), "owner_b@example.com")
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}

    ws_a = uuid.UUID(client.get("/api/v1/auth/me", headers=h_a).json()["workspace"]["id"])
    ws_b = uuid.UUID(client.get("/api/v1/auth/me", headers=h_b).json()["workspace"]["id"])
    assert ws_a != ws_b

    with SessionLocal() as db:
        page_a = _seed_messenger_page(db, ws_a, "PAGE_ISO_A")
        conv_a = MessengerConversation(
            workspace_id=ws_a,
            facebook_page_id=page_a.id,
            fb_thread_id="PAGE_ISO_A:PSID_A1",
            psid="PSID_A1",
            customer_name="Private Customer A",
            status="failed",
            unread_count=2,
            last_message_preview="Secret DM",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add(conv_a)
        db.flush()
        msg_a = MessengerMessage(
            workspace_id=ws_a,
            facebook_page_id=page_a.id,
            conversation_id=conv_a.id,
            sender_type="bot",
            body="Failed send",
            reply_mode="auto",
            delivery_status="failed",
            error_message="Temporary outage",
        )
        db.add(msg_a)
        db.commit()
        conv_a_id = str(conv_a.id)
        msg_a_id = str(msg_a.id)

    # Workspace A sees real alerts; Workspace B sees 0
    alerts_a = client.get("/api/v1/dashboard/alerts", headers=h_a).json()
    assert alerts_a["failed_messages"] == 1
    assert alerts_a["unread_messages"] == 2
    assert alerts_a["total_alerts"] == 1

    alerts_b = client.get("/api/v1/dashboard/alerts", headers=h_b).json()
    assert alerts_b["failed_messages"] == 0
    assert alerts_b["unread_messages"] == 0
    assert alerts_b["total_alerts"] == 0

    # Workspace B cannot list, read, reply, or retry Workspace A's conversation/message
    assert client.get("/api/v1/messenger/conversations", headers=h_b).json()["total"] == 0
    assert client.get(f"/api/v1/messenger/conversations/{conv_a_id}", headers=h_b).status_code == 403
    assert (
        client.post(
            f"/api/v1/messenger/conversations/{conv_a_id}/reply",
            json={"message": "intrude"},
            headers=h_b,
        ).status_code
        == 403
    )
    assert client.post(f"/api/v1/messenger/messages/{msg_a_id}/retry", headers=h_b).status_code == 403

    # Retry succeeds for Workspace A and never leaks token
    monkeypatch.setattr(
        "app.services.messenger_automation_service.send_messenger_message",
        lambda _pid, _tok, _psid, _txt: {"message_id": "m_retried_ok"},
    )
    retry_resp = client.post(f"/api/v1/messenger/messages/{msg_a_id}/retry", headers=h_a)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["delivery_status"] == "sent"
    assert "SECRET_MESSENGER_PAGE_TOKEN" not in retry_resp.text


def test_graph_api_messenger_sync_dedup_and_latest_only_reply(messenger_env, monkeypatch):
    SessionLocal, make_token, _settings = messenger_env
    now = datetime.now(timezone.utc)
    sent = []

    def fake_fetch(_fb_page_id, _tok, conv_limit=15, message_limit=10):
        return [
            {
                "thread_id": "t_100",
                "psid": "PSID_SYNC_1",
                "customer_name": "Sync User",
                "messages": [
                    {
                        "meta_message_id": "m_old_cust",
                        "is_from_page": False,
                        "sender_id": "PSID_SYNC_1",
                        "text": "hello old",
                        "attachments": [],
                        "event_timestamp": now - timedelta(minutes=10),
                    },
                    {
                        "meta_message_id": "m_latest_cust",
                        "is_from_page": False,
                        "sender_id": "PSID_SYNC_1",
                        "text": "hello now",
                        "attachments": [],
                        "event_timestamp": now - timedelta(minutes=1),
                    },
                ],
            }
        ]

    monkeypatch.setattr(
        "app.services.messenger_automation_service.fetch_page_recent_messenger_conversations",
        fake_fetch,
    )
    monkeypatch.setattr(
        "app.services.messenger_automation_service.send_messenger_message",
        lambda pid, _tok, psid, text: (sent.append((pid, psid, text)) or {"message_id": f"out_{len(sent)}"}),
    )

    client = TestClient(app)
    tok = make_token(str(uuid.uuid4()), "sync@example.com")
    headers = {"Authorization": f"Bearer {tok}"}
    ws_id = uuid.UUID(client.get("/api/v1/auth/me", headers=headers).json()["workspace"]["id"])

    with SessionLocal() as db:
        page = _seed_messenger_page(db, ws_id, "PAGE_SYNC")
        rs = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == ws_id))
        if rs is None:
            db.add(ReplySetting(workspace_id=ws_id, messenger_auto_reply=True))
        else:
            rs.messenger_auto_reply = True
        db.add(
            MessengerReplyRule(
                workspace_id=ws_id,
                facebook_page_id=page.id,
                name="Greeting",
                keyword="hello",
                reply_text="Hi there! How can we help?",
                match_type="contains",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

    # First sync: saves BOTH unseen customer messages, auto-replies ONLY to the latest one
    r1 = client.post("/api/v1/messenger/sync", headers=headers)
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["new_messages"] == 2
    assert body1["replied"] == 1
    assert len(sent) == 1
    assert sent[0] == ("PAGE_SYNC", "PSID_SYNC_1", "Hi there! How can we help?")

    # Second sync: strictly idempotent (0 new messages, 0 duplicate replies)
    r2 = client.post("/api/v1/messenger/sync", headers=headers)
    assert r2.status_code == 200
    assert r2.json()["new_messages"] == 0
    assert r2.json()["replied"] == 0
    assert len(sent) == 1

    # Verify customer name from Graph participants was saved
    convs = client.get("/api/v1/messenger/conversations", headers=headers).json()
    assert convs["total"] == 1
    assert convs["items"][0]["customer_name"] == "Sync User"


def test_polled_messenger_sync_replies_when_only_feed_webhook_subscribed(messenger_env, monkeypatch):
    """When a Page has valid Messenger perms & toggle ON but webhook_subscribed_fields=['feed'] only,
    Graph API polling sync MUST still auto-reply instead of silently dropping the message."""
    SessionLocal, make_token, _settings = messenger_env
    now = datetime.now(timezone.utc)
    sent = []

    def fake_fetch(_fb_page_id, _tok, conv_limit=15, message_limit=10):
        return [
            {
                "thread_id": "t_feed_only",
                "psid": "PSID_FEED_ONLY",
                "customer_name": "Polled User",
                "messages": [
                    {
                        "meta_message_id": "m_polled_no_wh",
                        "is_from_page": False,
                        "sender_id": "PSID_FEED_ONLY",
                        "text": "hello",
                        "attachments": [],
                        "event_timestamp": now - timedelta(seconds=30),
                    }
                ],
            }
        ]

    monkeypatch.setattr(
        "app.services.messenger_automation_service.fetch_page_recent_messenger_conversations",
        fake_fetch,
    )
    monkeypatch.setattr(
        "app.services.messenger_automation_service.send_messenger_message",
        lambda pid, _tok, psid, text: (sent.append((pid, psid, text)) or {"message_id": "out_polled_1"}),
    )

    client = TestClient(app)
    tok = make_token(str(uuid.uuid4()), "polled-feed-only@example.com")
    headers = {"Authorization": f"Bearer {tok}"}
    ws_id = uuid.UUID(client.get("/api/v1/auth/me", headers=headers).json()["workspace"]["id"])

    with SessionLocal() as db:
        page = _seed_messenger_page(db, ws_id, "PAGE_FEED_ONLY")
        page.webhook_subscribed = True
        page.webhook_subscribed_fields = json.dumps(["feed"])
        rs = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == ws_id))
        if rs is None:
            db.add(ReplySetting(workspace_id=ws_id, messenger_auto_reply=True))
        else:
            rs.messenger_auto_reply = True
        db.add(
            MessengerReplyRule(
                workspace_id=ws_id,
                facebook_page_id=page.id,
                name="Hello Rule",
                keyword="hello",
                reply_text="Hi! Polling reply worked.",
                match_type="contains",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

    resp = client.post("/api/v1/messenger/sync", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["new_messages"] == 1
    assert body["replied"] == 1
    assert sent == [("PAGE_FEED_ONLY", "PSID_FEED_ONLY", "Hi! Polling reply worked.")]

    # Strict UI readiness check still accurately reports missing 'messages' webhook blocker
    pages_list = client.get("/api/v1/pages", headers=headers).json()["items"]
    assert pages_list[0]["messenger_automation_ready"] is False
    assert any("messages" in b for b in pages_list[0]["messenger_automation_blockers"])


from datetime import datetime, timedelta, timezone
import json
import uuid

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.main import app as fastapi_app
import app.models  # noqa: F401
from app.models.ai_config import WorkspaceAICredential
from app.models.comment import Comment
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.user import User
from app.models.workspace import Workspace
from app.services import ai_reply_service, comment_automation_service, messenger_automation_service
from app.services.ai_providers import AIGeneratedReply, AIProviderError


@pytest.fixture()
def s41_db(monkeypatch):
    monkeypatch.setenv("META_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("META_APP_SECRET", "test-app-secret-step41")
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    yield SessionLocal

    Base.metadata.drop_all(engine)
    engine.dispose()
    get_settings.cache_clear()


class _FakeAdapter:
    def __init__(self, *, provider: str, result=None, error=None):
        self.provider_key = provider
        self._result = result
        self._error = error
        self.calls = []

    async def generate_reply(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._result


def _seed(
    db,
    *,
    name: str = "WS",
    fb_page_id: str = "pg_41",
    comment_auto_reply: bool = True,
    messenger_auto_reply: bool = True,
    comment_mode: str = "auto_reply",
    messenger_mode: str = "auto_reply",
    active_provider: str | None = "gemini",
    automation_enabled: bool = True,
    messenger_automation_enabled: bool = True,
):
    ws = Workspace(name=name, slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}")
    db.add(ws)
    db.flush()

    setting = ReplySetting(
        workspace_id=ws.id,
        comment_auto_reply=comment_auto_reply,
        messenger_auto_reply=messenger_auto_reply,
        comment_reply_mode=comment_mode,
        messenger_reply_mode=messenger_mode,
        active_ai_provider=active_provider,
        comment_ai_instruction="Short comment reply.",
        messenger_ai_instruction="Short Messenger reply.",
        default_comment_reply="Default comment reply",
        default_messenger_reply="Default messenger reply",
    )
    db.add(setting)

    perms = [
        "pages_show_list",
        "pages_read_engagement",
        "pages_read_user_content",
        "pages_manage_engagement",
        "pages_manage_metadata",
        "pages_messaging",
    ]
    page = FacebookPage(
        workspace_id=ws.id,
        fb_page_id=fb_page_id,
        name=f"Page {fb_page_id}",
        is_connected=True,
        connection_status="connected",
        token_is_valid=True,
        encrypted_page_access_token=encrypt_token(f"EAAG_TOK_{fb_page_id}"),
        granted_permissions=json.dumps(perms),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed", "messages", "messaging_postbacks"]),
        automation_enabled=automation_enabled,
        messenger_automation_enabled=messenger_automation_enabled,
    )
    db.add(page)
    db.flush()

    if active_provider:
        db.add(
            WorkspaceAICredential(
                workspace_id=ws.id,
                provider=active_provider,
                encrypted_api_key=encrypt_token("AIzaFakeStep41Key1234"),
                key_last4="1234",
                selected_model="gemini-2.0-flash",
            )
        )
    db.commit()
    return ws, setting, page


# ---------------------------------------------------------------------------
# 1-7: AI Toggle Independence & Safety Switches
# ---------------------------------------------------------------------------
def test_1_comment_ai_works_when_legacy_toggle_off(s41_db, monkeypatch):
    sent = []
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda cid, tok, msg: (sent.append(msg) or {"id": f"r_{cid}"}))
    monkeypatch.setattr(
        ai_reply_service,
        "get_provider_adapter",
        lambda _: _FakeAdapter(provider="gemini", result=AIGeneratedReply(text="AI comment OK", provider="gemini", model="gemini-2.0-flash")),
    )
    with s41_db() as db:
        _, _, page = _seed(db, comment_auto_reply=False, comment_mode="ai_reply")
        c = comment_automation_service.process_comment_event(
            db,
            {"fb_page_id": page.fb_page_id, "fb_comment_id": "c_leg_off", "verb": "add", "sender_id": "u1", "sender_name": "U", "message": "Hi"},
            enrich_from_meta=False,
        )
        assert c.reply_status == "replied"
        assert c.reply_mode == "ai_reply"
        assert sent == ["AI comment OK"]


def test_2_messenger_ai_works_when_legacy_toggle_off(s41_db, monkeypatch):
    sent = []
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda pid, tok, psid, msg: (sent.append(msg) or {"message_id": "m_out_1"}))
    monkeypatch.setattr(
        ai_reply_service,
        "get_provider_adapter",
        lambda _: _FakeAdapter(provider="gemini", result=AIGeneratedReply(text="AI DM OK", provider="gemini", model="gemini-2.0-flash")),
    )
    with s41_db() as db:
        _, _, page = _seed(db, messenger_auto_reply=False, messenger_mode="ai_reply")
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "psid_1",
                "meta_message_id": "mid_1",
                "message_type": "text",
                "text": "Hello",
                "event_timestamp": datetime.now(timezone.utc),
            },
            enrich_profile=False,
        )
        assert sent == ["AI DM OK"]


def test_3_and_4_legacy_auto_reply_remains_blocked_when_toggle_off(s41_db, monkeypatch):
    sent_c, sent_m = [], []
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda *a: sent_c.append(a))
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda *a: sent_m.append(a))
    with s41_db() as db:
        ws, _, page = _seed(
            db,
            comment_auto_reply=False,
            messenger_auto_reply=False,
            comment_mode="auto_reply",
            messenger_mode="auto_reply",
        )
        db.add(CommentReplyRule(workspace_id=ws.id, facebook_page_id=page.id, name="R", keyword="hi", reply_text="auto c", is_enabled=True))
        db.add(MessengerReplyRule(workspace_id=ws.id, facebook_page_id=page.id, name="R", keyword="hi", reply_text="auto m", is_enabled=True))
        db.commit()

        c = comment_automation_service.process_comment_event(
            db,
            {"fb_page_id": page.fb_page_id, "fb_comment_id": "c_blk", "verb": "add", "sender_id": "u1", "sender_name": "U", "message": "hi"},
            enrich_from_meta=False,
        )
        assert c.reply_status == "skipped"
        assert sent_c == []

        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p1",
                "meta_message_id": "m_blk",
                "message_type": "text",
                "text": "hi",
                "event_timestamp": datetime.now(timezone.utc),
            },
            enrich_profile=False,
        )
        assert sent_m == []


def test_5_and_6_page_and_conversation_switches_still_block_ai(s41_db, monkeypatch):
    adapter = _FakeAdapter(provider="gemini", result=AIGeneratedReply(text="Nope", provider="gemini", model="gemini-2.0-flash"))
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: adapter)
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda *a: (_ for _ in ()).throw(AssertionError("Meta must not be called")))
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda *a: (_ for _ in ()).throw(AssertionError("Meta must not be called")))

    with s41_db() as db:
        ws, _, page = _seed(
            db,
            comment_auto_reply=False,
            messenger_auto_reply=False,
            comment_mode="ai_reply",
            messenger_mode="ai_reply",
            automation_enabled=False,
            messenger_automation_enabled=False,
        )
        c = comment_automation_service.process_comment_event(
            db,
            {"fb_page_id": page.fb_page_id, "fb_comment_id": "c_pg_off", "verb": "add", "sender_id": "u1", "sender_name": "U", "message": "hi"},
            enrich_from_meta=False,
        )
        assert c.reply_status == "skipped"

        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p_off",
                "meta_message_id": "m_pg_off",
                "message_type": "text",
                "text": "hi",
                "event_timestamp": datetime.now(timezone.utc),
            },
            enrich_profile=False,
        )
        assert adapter.calls == []

        # Enable Page Messenger switch, disable conv.ai_auto_reply_enabled
        page.messenger_automation_enabled = True
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id=f"{page.fb_page_id}:p_conv_off",
            psid="p_conv_off",
            customer_name="Cust",
            ai_auto_reply_enabled=False,
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add(conv)
        db.commit()

        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p_conv_off",
                "meta_message_id": "m_conv_off",
                "message_type": "text",
                "text": "hi",
                "event_timestamp": datetime.now(timezone.utc),
            },
            enrich_profile=False,
        )
        assert adapter.calls == []


def test_7_manual_mode_never_sends(s41_db, monkeypatch):
    adapter = _FakeAdapter(provider="gemini", result=AIGeneratedReply(text="Nope", provider="gemini", model="gemini-2.0-flash"))
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: adapter)
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda *a: (_ for _ in ()).throw(AssertionError("Meta must not be called")))
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda *a: (_ for _ in ()).throw(AssertionError("Meta must not be called")))

    with s41_db() as db:
        _, _, page = _seed(db, comment_mode="manual", messenger_mode="manual")
        c = comment_automation_service.process_comment_event(
            db,
            {"fb_page_id": page.fb_page_id, "fb_comment_id": "c_man", "verb": "add", "sender_id": "u1", "sender_name": "U", "message": "hi"},
            enrich_from_meta=False,
        )
        assert c.reply_status == "skipped"
        assert c.reply_mode == "manual"
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p_man",
                "meta_message_id": "m_man",
                "message_type": "text",
                "text": "hi",
                "event_timestamp": datetime.now(timezone.utc),
            },
            enrich_profile=False,
        )
        assert adapter.calls == []


# ---------------------------------------------------------------------------
# 8-14: Retry Safety & Ambiguous Post-Send DB Failure
# ---------------------------------------------------------------------------
def test_8_to_11_retry_rejects_existing_meta_id_and_inflight_states(s41_db, monkeypatch):
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda *a: (_ for _ in ()).throw(AssertionError("Must not resend")))
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda *a: (_ for _ in ()).throw(AssertionError("Must not resend")))

    with s41_db() as db:
        ws, _, page = _seed(db)

        # 8. Comment with existing meta_reply_id
        c_mid = Comment(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_comment_id="c_has_mid",
            customer_name="U",
            comment_text="hi",
            reply_text="hello",
            reply_status="failed",
            meta_reply_id="meta_r_existing",
        )
        # 9. Comment in processing state
        c_proc = Comment(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_comment_id="c_proc",
            customer_name="U",
            comment_text="hi",
            reply_text="hello",
            reply_status="processing",
        )
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id=f"{page.fb_page_id}:psid_r",
            psid="psid_r",
            customer_name="Cust",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add_all([c_mid, c_proc, conv])
        db.flush()

        # 10. Messenger message with existing meta_message_id
        m_mid = MessengerMessage(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            conversation_id=conv.id,
            sender_type="bot",
            body="hello",
            reply_mode="auto",
            delivery_status="failed",
            meta_message_id="mid_existing",
        )
        # 11. Messenger messages in pending / processing state
        m_pend = MessengerMessage(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            conversation_id=conv.id,
            sender_type="bot",
            body="hello",
            reply_mode="auto",
            delivery_status="pending",
        )
        m_proc = MessengerMessage(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            conversation_id=conv.id,
            sender_type="bot",
            body="hello",
            reply_mode="auto",
            delivery_status="processing",
        )
        db.add_all([m_mid, m_pend, m_proc])
        db.commit()

        with pytest.raises(ValueError, match="Meta reply ID"):
            comment_automation_service.retry_failed_comment(db, page, c_mid)
        with pytest.raises(ValueError, match="processing"):
            comment_automation_service.retry_failed_comment(db, page, c_proc)
        with pytest.raises(ValueError, match="Meta message ID"):
            messenger_automation_service.retry_failed_messenger_message(db, page, conv, m_mid)
        with pytest.raises(ValueError, match="pending/processing"):
            messenger_automation_service.retry_failed_messenger_message(db, page, conv, m_pend)
        with pytest.raises(ValueError, match="pending/processing"):
            messenger_automation_service.retry_failed_messenger_message(db, page, conv, m_proc)


def test_12_ambiguous_post_send_db_commit_failure_prevents_duplicate_send(s41_db, monkeypatch):
    comment_sends, msg_sends = [], []
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda cid, tok, txt: (comment_sends.append(cid) or {"id": "meta_r_ambig"}))
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda pid, tok, psid, txt: (msg_sends.append(psid) or {"message_id": "meta_m_ambig"}))

    with s41_db() as db:
        ws, _, page = _seed(db)
        c = Comment(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_comment_id="c_ambig",
            customer_name="U",
            comment_text="hi",
            reply_status="pending",
            reply_mode="ai_reply",
            ai_provider="gemini",
            ai_model="gemini-2.0-flash",
        )
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id=f"{page.fb_page_id}:p_ambig",
            psid="p_ambig",
            customer_name="Cust",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add_all([c, conv])
        db.commit()

        # Fail the SECOND commit (post-Meta-send commit) for Comment
        orig_commit = db.commit
        commit_counter = {"n": 0}

        def fail_second_commit():
            commit_counter["n"] += 1
            if commit_counter["n"] == 2:
                raise OperationalError("COMMIT", {}, Exception("simulated db drop"))
            return orig_commit()

        monkeypatch.setattr(db, "commit", fail_second_commit)
        res_c = comment_automation_service._send_reply_for_comment(
            db, page, c, "Hello", mode="ai_reply", ai_provider="gemini", ai_model="gemini-2.0-flash"
        )
        assert len(comment_sends) == 1
        assert res_c.reply_status == "processing"  # Fails closed!

        # Subsequent retry must refuse to resend
        with pytest.raises(ValueError, match="processing"):
            comment_automation_service.retry_failed_comment(db, page, res_c)
        assert len(comment_sends) == 1

        # Fail the SECOND commit (post-Meta-send commit) for Messenger
        commit_counter["n"] = 0
        res_m = messenger_automation_service._send_outgoing_message(
            db, page, conv, "Hello DM", original_text="Hi", mode="ai_reply", ai_provider="gemini", ai_model="gemini-2.0-flash"
        )
        assert len(msg_sends) == 1
        assert res_m.delivery_status == "pending"  # Fails closed!

        with pytest.raises(ValueError, match="pending/processing"):
            messenger_automation_service.retry_failed_messenger_message(db, page, conv, res_m)
        assert len(msg_sends) == 1


def test_13_and_14_ai_retry_preserves_metadata_and_auto_retry_intact(s41_db, monkeypatch):
    monkeypatch.setattr(comment_automation_service, "reply_to_comment", lambda cid, tok, txt: {"id": f"r_{cid}"})
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda pid, tok, psid, txt: {"message_id": "m_retry_ok"})

    with s41_db() as db:
        ws, _, page = _seed(db)
        # 13. AI comment retry with saved reply text preserves provider/model/mode
        c_ai = Comment(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_comment_id="c_ai_retry",
            customer_name="U",
            comment_text="price?",
            reply_text="AI saved draft",
            reply_status="failed",
            reply_mode="ai_reply",
            ai_provider="gemini",
            ai_model="gemini-2.0-flash",
        )
        # 14. Normal Auto Reply retry via keyword rule remains intact
        db.add(CommentReplyRule(workspace_id=ws.id, facebook_page_id=page.id, name="AutoR", keyword="price", reply_text="Auto retry reply", is_enabled=True))
        c_auto = Comment(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_comment_id="c_auto_retry",
            customer_name="U",
            comment_text="price please",
            reply_status="failed",
            reply_mode="auto",
        )
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id=f"{page.fb_page_id}:p_ret",
            psid="p_ret",
            customer_name="Cust",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add_all([c_ai, c_auto, conv])
        db.flush()
        m_ai = MessengerMessage(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            conversation_id=conv.id,
            sender_type="bot",
            body="AI DM draft",
            reply_mode="ai_reply",
            ai_provider="gemini",
            ai_model="gemini-2.0-flash",
            delivery_status="failed",
        )
        db.add(m_ai)
        db.commit()

        res_ai = comment_automation_service.retry_failed_comment(db, page, c_ai)
        assert res_ai.reply_status == "replied"
        assert res_ai.reply_mode == "ai_reply"
        assert res_ai.ai_provider == "gemini"
        assert res_ai.ai_model == "gemini-2.0-flash"

        ai_log = db.scalar(select(ReplyLog).where(ReplyLog.comment_id == c_ai.id))
        assert ai_log.reply_mode == "ai_reply"
        assert ai_log.ai_provider == "gemini"
        assert ai_log.ai_model == "gemini-2.0-flash"

        res_auto = comment_automation_service.retry_failed_comment(db, page, c_auto)
        assert res_auto.reply_status == "replied"
        assert res_auto.reply_text == "Auto retry reply"
        assert res_auto.reply_mode == "auto"

        res_m_ai = messenger_automation_service.retry_failed_messenger_message(db, page, conv, m_ai)
        assert res_m_ai.delivery_status == "sent"
        assert res_m_ai.reply_mode == "ai_reply"
        assert res_m_ai.ai_provider == "gemini"
        assert res_m_ai.ai_model == "gemini-2.0-flash"


# ---------------------------------------------------------------------------
# 15-17: Messenger Conversation Status Safety
# ---------------------------------------------------------------------------
def test_15_outside_window_preserves_conversation_status(s41_db, monkeypatch):
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: (_ for _ in ()).throw(AssertionError("AI must not be called")))
    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", lambda *a: (_ for _ in ()).throw(AssertionError("Meta must not be called")))

    with s41_db() as db:
        ws, _, page = _seed(db, messenger_auto_reply=False, messenger_mode="ai_reply")
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id=f"{page.fb_page_id}:p_old_st",
            psid="p_old_st",
            customer_name="Old Cust",
            status="replied",
            last_customer_message_at=datetime.now(timezone.utc) - timedelta(hours=30),
        )
        db.add(conv)
        db.commit()

        # Process an old message from 30h ago — status must NOT become 'failed'
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p_old_st",
                "meta_message_id": "mid_old_st",
                "message_type": "text",
                "text": "old ping",
                "event_timestamp": datetime.now(timezone.utc) - timedelta(hours=28),
            },
            enrich_profile=False,
        )
        db.refresh(conv)
        assert conv.status != "failed"
        fail_log = db.scalar(select(ReplyLog).where(ReplyLog.platform == "messenger"))
        assert fail_log is not None
        assert "[outside_window]" in (fail_log.error_message or "")


def test_16_and_17_new_inbound_and_manual_reply_work_after_ai_failure(s41_db, monkeypatch):
    sent_counter = {"n": 0}

    def _fake_send(pid, tok, psid, txt):
        sent_counter["n"] += 1
        return {"message_id": f"m_manual_after_{sent_counter['n']}"}

    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", _fake_send)
    fail_adapter = _FakeAdapter(provider="gemini", error=AIProviderError("Down", provider="gemini", category="timeout"))
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: fail_adapter)

    with s41_db() as db:
        _, _, page = _seed(db, messenger_auto_reply=False, messenger_mode="ai_reply")
        now = datetime.now(timezone.utc)
        in1 = messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p_rec",
                "meta_message_id": "mid_rec_1",
                "message_type": "text",
                "text": "Hi 1",
                "event_timestamp": now,
            },
            enrich_profile=False,
        )
        conv = db.scalar(select(MessengerConversation).where(MessengerConversation.id == in1.conversation_id))
        assert conv.status == "failed"

        # 16. New inbound message is still processed after AI failure
        ok_adapter = _FakeAdapter(provider="gemini", result=AIGeneratedReply(text="Recovered AI reply", provider="gemini", model="gemini-2.0-flash"))
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: ok_adapter)
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "p_rec",
                "meta_message_id": "mid_rec_2",
                "message_type": "text",
                "text": "Hi 2",
                "event_timestamp": now + timedelta(seconds=5),
            },
            enrich_profile=False,
        )
        db.refresh(conv)
        assert conv.status == "replied"

        # 17. Manual agent reply works even when conversation status is 'failed'
        conv.status = "failed"
        db.commit()
        manual = messenger_automation_service.send_manual_messenger_reply(db, page, conv, "Agent reply")
        assert manual.delivery_status == "sent"
        db.refresh(conv)
        assert conv.status == "replied"


# ---------------------------------------------------------------------------
# 18: Route-level Workspace Defense on Messenger Retry Endpoint
# ---------------------------------------------------------------------------
def test_18_messenger_retry_route_rejects_foreign_workspace_page(s41_db):
    with s41_db() as db:
        ws_a, _, _page_a = _seed(db, name="WS A", fb_page_id="pg_ra")
        ws_b, _, page_b = _seed(db, name="WS B", fb_page_id="pg_rb")

        user_a = User(
            supabase_user_id=uuid.uuid4(),
            workspace_id=ws_a.id,
            email="a@example.com",
            role="customer",
        )
        db.add(user_a)
        db.flush()

        # Simulate mismatched record where message/conv claim ws_a but point to ws_b's Page
        conv = MessengerConversation(
            workspace_id=ws_a.id,
            facebook_page_id=page_b.id,
            fb_thread_id="pg_rb:mismatch",
            psid="mismatch",
            customer_name="Mismatch",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add(conv)
        db.flush()
        msg = MessengerMessage(
            workspace_id=ws_a.id,
            facebook_page_id=page_b.id,
            conversation_id=conv.id,
            sender_type="bot",
            body="Should not send",
            reply_mode="auto",
            delivery_status="failed",
        )
        db.add(msg)
        db.commit()

        fastapi_app.dependency_overrides[get_db] = lambda: db
        fastapi_app.dependency_overrides[get_current_user] = lambda: user_a
        try:
            client = TestClient(fastapi_app)
            resp = client.post(f"/api/v1/messenger/messages/{msg.id}/retry")
            assert resp.status_code == 403
        finally:
            fastapi_app.dependency_overrides.clear()

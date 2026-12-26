from datetime import datetime, timedelta, timezone
import json
import logging
import uuid

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.database.base import Base
import app.models  # noqa: F401
from app.models.ai_config import WorkspaceAICredential
from app.models.comment import Comment
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.messenger_reply_rule import MessengerReplyRule
from app.models.reply_log import ReplyLog
from app.models.reply_setting import ReplySetting
from app.models.workspace import Workspace
from app.services import ai_reply_service, comment_automation_service, messenger_automation_service
from app.services.ai_providers import AIGeneratedReply, AIProviderError
from app.services.ai_reply_service import generate_ai_reply_for_channel, resolve_reply_mode


@pytest.fixture()
def step4_db(monkeypatch):
    fernet_key = Fernet.generate_key().decode()
    monkeypatch.setenv("META_TOKEN_ENCRYPTION_KEY", fernet_key)
    monkeypatch.setenv("META_APP_SECRET", "test-app-secret-step4")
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


def _seed_workspace_and_page(
    db,
    *,
    name: str = "WS One",
    fb_page_id: str = "100001",
    comment_mode: str = "auto_reply",
    messenger_mode: str = "auto_reply",
    comment_auto_reply: bool = True,
    messenger_auto_reply: bool = True,
    active_provider: str | None = None,
    comment_instruction: str = "Keep comment replies concise and friendly.",
    messenger_instruction: str = "Keep Messenger replies helpful and polite.",
    default_comment_reply: str | None = "Default comment reply",
    default_messenger_reply: str | None = "Default messenger reply",
):
    ws = Workspace(name=name, slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}")
    db.add(ws)
    db.flush()

    setting = ReplySetting(
        workspace_id=ws.id,
        comment_auto_reply=comment_auto_reply,
        messenger_auto_reply=messenger_auto_reply,
        default_comment_reply=default_comment_reply,
        default_messenger_reply=default_messenger_reply,
        active_ai_provider=active_provider,
        comment_reply_mode=comment_mode,
        messenger_reply_mode=messenger_mode,
        comment_ai_instruction=comment_instruction,
        messenger_ai_instruction=messenger_instruction,
    )
    db.add(setting)

    all_perms = [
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
        encrypted_page_access_token=encrypt_token(f"EAAG_SECRET_TOKEN_{fb_page_id}"),
        granted_permissions=json.dumps(all_perms),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed", "messages", "messaging_postbacks"]),
        automation_enabled=True,
        messenger_automation_enabled=True,
    )
    db.add(page)
    db.commit()
    return ws, setting, page


def _add_credential(db, workspace_id, provider: str, api_key: str, model: str | None):
    cred = WorkspaceAICredential(
        workspace_id=workspace_id,
        provider=provider,
        encrypted_api_key=encrypt_token(api_key),
        key_last4=api_key[-4:],
        selected_model=model,
    )
    db.add(cred)
    db.commit()
    return cred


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


# ---------------------------------------------------------------------------
# A. Reply Mode Resolution
# ---------------------------------------------------------------------------
def test_reply_mode_resolution_priority():
    assert resolve_reply_mode("manual", "ai_reply") == "manual"
    assert resolve_reply_mode("ai_reply", "auto_reply") == "ai_reply"
    assert resolve_reply_mode("auto_reply", "manual") == "auto_reply"
    assert resolve_reply_mode(None, "ai_reply") == "ai_reply"
    assert resolve_reply_mode("", "manual") == "manual"
    assert resolve_reply_mode("invalid", "ai_reply") == "ai_reply"
    assert resolve_reply_mode(None, None) == "auto_reply"
    assert resolve_reply_mode("invalid", "unknown") == "auto_reply"


# ---------------------------------------------------------------------------
# B. AI Generation Service (all 4 providers + failure categories)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "provider,model,api_key",
    [
        ("gemini", "gemini-2.0-flash", "AIzaFakeGeminiSecret1234"),
        ("openai", "gpt-4o-mini", "sk-openai-fake-secret-1234"),
        ("openrouter", "openai/gpt-4o-mini", "sk-or-fake-secret-1234"),
        ("xkiro", "anthropic/claude-3-5-sonnet", "xk-fake-secret-1234"),
    ],
)
def test_ai_generation_all_four_providers_success(step4_db, monkeypatch, provider, model, api_key):
    with step4_db() as db:
        ws, setting, _ = _seed_workspace_and_page(
            db,
            name=f"WS-{provider}",
            fb_page_id=f"pg-{provider}",
            active_provider=provider,
            comment_mode="ai_reply",
            comment_instruction="Respond in short English sentences.",
        )
        _add_credential(db, ws.id, provider, api_key, model)

        adapter = _FakeAdapter(
            provider=provider,
            result=AIGeneratedReply(
                text=f"Hello from {provider}!",
                provider=provider,
                model=model,
                usage={"total_tokens": 42},
            ),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: adapter)

        res = generate_ai_reply_for_channel(
            db,
            workspace_id=ws.id,
            channel="comment",
            user_message="What is the price?",
            reply_setting=setting,
        )
        assert res.ok is True
        assert res.text == f"Hello from {provider}!"
        assert res.provider == provider
        assert res.model == model
        assert res.usage == {"total_tokens": 42}
        assert len(adapter.calls) == 1
        assert adapter.calls[0]["api_key"] == api_key
        assert adapter.calls[0]["model"] == model
        assert adapter.calls[0]["system_instruction"] == "Respond in short English sentences."


def test_ai_generation_missing_config_and_provider_errors(step4_db, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    secret_key = "sk-super-secret-do-not-log-9999"

    with step4_db() as db:
        ws, setting, _ = _seed_workspace_and_page(db, active_provider=None)

        # Missing provider
        r_no_prov = generate_ai_reply_for_channel(
            db, workspace_id=ws.id, channel="comment", user_message="Hi", reply_setting=setting
        )
        assert r_no_prov.ok is False
        assert r_no_prov.error_category == "missing_provider"

        # Missing credential
        setting.active_ai_provider = "openai"
        db.commit()
        r_no_cred = generate_ai_reply_for_channel(
            db, workspace_id=ws.id, channel="comment", user_message="Hi", reply_setting=setting
        )
        assert r_no_cred.ok is False
        assert r_no_cred.error_category == "missing_credential"

        # Missing model
        cred = _add_credential(db, ws.id, "openai", secret_key, None)
        r_no_model = generate_ai_reply_for_channel(
            db, workspace_id=ws.id, channel="comment", user_message="Hi", reply_setting=setting
        )
        assert r_no_model.ok is False
        assert r_no_model.error_category == "missing_model"

        cred.selected_model = "gpt-4o-mini"
        db.commit()

        # Provider error categories
        for category in ("invalid_key", "timeout", "rate_limit", "model_not_found"):
            err_adapter = _FakeAdapter(
                provider="openai",
                error=AIProviderError(
                    f"Upstream failed with key {secret_key}",
                    provider="openai",
                    category=category,
                    secret=secret_key,
                ),
            )
            monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: err_adapter)
            res = generate_ai_reply_for_channel(
                db, workspace_id=ws.id, channel="comment", user_message="Price please", reply_setting=setting
            )
            assert res.ok is False
            assert res.error_category == category
            assert secret_key not in (res.error_message or "")

        # Empty response rejected
        empty_adapter = _FakeAdapter(
            provider="openai",
            result=AIGeneratedReply(text="   ", provider="openai", model="gpt-4o-mini"),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: empty_adapter)
        r_empty = generate_ai_reply_for_channel(
            db, workspace_id=ws.id, channel="comment", user_message="Price please", reply_setting=setting
        )
        assert r_empty.ok is False
        assert r_empty.error_category == "empty_response"

        # Secret echo rejected
        echo_adapter = _FakeAdapter(
            provider="openai",
            result=AIGeneratedReply(text=f"Your key is {secret_key}", provider="openai", model="gpt-4o-mini"),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: echo_adapter)
        r_echo = generate_ai_reply_for_channel(
            db, workspace_id=ws.id, channel="comment", user_message="Reveal key", reply_setting=setting
        )
        assert r_echo.ok is False
        assert r_echo.error_category == "invalid_response"

    assert secret_key not in caplog.text


# ---------------------------------------------------------------------------
# C. Comment Workflow Integration
# ---------------------------------------------------------------------------
def test_comment_ai_success_dedup_and_no_fallback_on_failure(step4_db, monkeypatch):
    meta_calls = []

    def fake_reply_to_comment(fb_comment_id, page_token, message):
        meta_calls.append((fb_comment_id, message))
        return {"id": f"reply_{fb_comment_id}"}

    monkeypatch.setattr(comment_automation_service, "reply_to_comment", fake_reply_to_comment)

    with step4_db() as db:
        ws, setting, page = _seed_workspace_and_page(
            db,
            active_provider="gemini",
            comment_mode="ai_reply",
            comment_instruction="Answer about prices briefly.",
        )
        _add_credential(db, ws.id, "gemini", "AIzaCommentSecret1111", "gemini-2.0-flash")

        # Add a keyword rule + default reply to prove AI NEVER falls back to auto_reply
        db.add(
            CommentReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                name="Price Rule",
                keyword="price",
                reply_text="AUTO RULE REPLY SHOULD NOT BE USED",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

        # 1. Successful AI generation and send
        ok_adapter = _FakeAdapter(
            provider="gemini",
            result=AIGeneratedReply(
                text="The price is $25.",
                provider="gemini",
                model="gemini-2.0-flash",
            ),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: ok_adapter)

        ev = {
            "fb_page_id": page.fb_page_id,
            "fb_comment_id": "c_ai_1",
            "fb_post_id": "post_1",
            "verb": "add",
            "sender_id": "cust_1",
            "sender_name": "Rahim",
            "message": "What is the price?",
            "comment_created_at": datetime.now(timezone.utc),
        }
        c1 = comment_automation_service.process_comment_event(db, ev, enrich_from_meta=False)
        assert c1.reply_status == "replied"
        assert c1.reply_mode == "ai_reply"
        assert c1.ai_provider == "gemini"
        assert c1.ai_model == "gemini-2.0-flash"
        assert c1.reply_text == "The price is $25."
        assert len(meta_calls) == 1

        # 2. Duplicate comment event does not generate or send twice
        c1_dup = comment_automation_service.process_comment_event(db, ev, enrich_from_meta=False)
        assert c1_dup.id == c1.id
        assert len(meta_calls) == 1
        assert len(ok_adapter.calls) == 1

        log = db.scalar(select(ReplyLog).where(ReplyLog.comment_id == c1.id))
        assert log is not None
        assert log.reply_mode == "ai_reply"
        assert log.ai_provider == "gemini"
        assert log.ai_model == "gemini-2.0-flash"
        assert log.status == "replied"

        # 3. AI failure prevents Meta send AND does NOT fall back to keyword rule or default reply
        fail_adapter = _FakeAdapter(
            provider="gemini",
            error=AIProviderError("Rate limited", provider="gemini", category="rate_limit"),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: fail_adapter)

        ev_fail = dict(ev, fb_comment_id="c_ai_fail", message="Tell me the price please")
        c_fail = comment_automation_service.process_comment_event(db, ev_fail, enrich_from_meta=False)
        assert c_fail.reply_status == "failed"
        assert c_fail.reply_mode == "ai_reply"
        assert c_fail.ai_provider == "gemini"
        assert "[rate_limit]" in (c_fail.error_message or "")
        assert len(meta_calls) == 1  # Still 1! Meta was NOT called

        fail_log = db.scalar(select(ReplyLog).where(ReplyLog.comment_id == c_fail.id))
        assert fail_log is not None
        assert fail_log.status == "failed"
        assert fail_log.reply_mode == "ai_reply"

        # Retry on failed AI comment without saved reply must NOT fall back to keyword rule
        with pytest.raises(ValueError, match="AI reply generation failed"):
            comment_automation_service.retry_failed_comment(db, page, c_fail)

        # 4. Manual mode stops automatic processing
        setting.comment_reply_mode = "manual"
        db.commit()
        ev_manual = dict(ev, fb_comment_id="c_manual_1", message="Price?")
        c_man = comment_automation_service.process_comment_event(db, ev_manual, enrich_from_meta=False)
        assert c_man.reply_status == "skipped"
        assert c_man.reply_mode == "manual"
        assert len(meta_calls) == 1

        # 5. Existing Auto Reply mode remains unchanged
        setting.comment_reply_mode = "auto_reply"
        db.commit()
        ev_auto = dict(ev, fb_comment_id="c_auto_1", message="price please")
        c_auto = comment_automation_service.process_comment_event(db, ev_auto, enrich_from_meta=False)
        assert c_auto.reply_status == "replied"
        assert c_auto.reply_mode == "auto"
        assert c_auto.reply_text == "AUTO RULE REPLY SHOULD NOT BE USED"
        assert len(meta_calls) == 2


# ---------------------------------------------------------------------------
# D. Messenger Workflow Integration
# ---------------------------------------------------------------------------
def test_messenger_ai_success_window_dedup_and_no_fallback(step4_db, monkeypatch):
    meta_sent = []

    def fake_send_messenger(fb_page_id, token, psid, text):
        meta_sent.append((psid, text))
        return {"message_id": f"mid_out_{len(meta_sent)}"}

    monkeypatch.setattr(messenger_automation_service, "send_messenger_message", fake_send_messenger)

    with step4_db() as db:
        ws, setting, page = _seed_workspace_and_page(
            db,
            active_provider="openrouter",
            messenger_mode="ai_reply",
            messenger_instruction="Be polite and concise in Messenger.",
        )
        _add_credential(db, ws.id, "openrouter", "sk-or-msg-secret-2222", "openai/gpt-4o-mini")

        db.add(
            MessengerReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                name="Price Msg Rule",
                keyword="price",
                match_type="contains",
                reply_text="AUTO MSG RULE SHOULD NOT BE USED",
                priority=100,
                is_enabled=True,
            )
        )
        db.commit()

        now = datetime.now(timezone.utc)

        # 1. Successful Messenger AI generation and send
        ok_adapter = _FakeAdapter(
            provider="openrouter",
            result=AIGeneratedReply(
                text="Hi! Delivery takes 2 days and costs $25.",
                provider="openrouter",
                model="openai/gpt-4o-mini",
            ),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: ok_adapter)

        ev1 = {
            "fb_page_id": page.fb_page_id,
            "field": "messages",
            "verb": "message",
            "psid": "psid_1",
            "recipient_id": page.fb_page_id,
            "meta_message_id": "mid_in_1",
            "message_type": "text",
            "text": "What is the price?",
            "event_timestamp": now,
        }
        in1 = messenger_automation_service.process_messenger_event(db, ev1, enrich_profile=False)
        assert in1 is not None
        assert len(meta_sent) == 1

        out1 = db.scalar(
            select(MessengerMessage).where(
                MessengerMessage.conversation_id == in1.conversation_id,
                MessengerMessage.sender_type == "bot",
            )
        )
        assert out1 is not None
        assert out1.delivery_status == "sent"
        assert out1.reply_mode == "ai_reply"
        assert out1.ai_provider == "openrouter"
        assert out1.ai_model == "openai/gpt-4o-mini"

        # 2. Duplicate message event does not send twice
        messenger_automation_service.process_messenger_event(db, ev1, enrich_profile=False)
        assert len(meta_sent) == 1
        assert len(ok_adapter.calls) == 1

        # 3. Context passed on second message within conversation
        ev2 = dict(ev1, meta_message_id="mid_in_2", text="Do you accept cash?", event_timestamp=now + timedelta(seconds=5))
        messenger_automation_service.process_messenger_event(db, ev2, enrich_profile=False)
        assert len(ok_adapter.calls) == 2
        ctx = ok_adapter.calls[1]["context_messages"]
        assert any(t["role"] == "user" and "price" in t["content"] for t in ctx)
        assert any(t["role"] == "assistant" and "$25" in t["content"] for t in ctx)
        assert len(meta_sent) == 2

        # 4. AI failure prevents Meta send and does NOT fall back to auto_reply rule
        fail_adapter = _FakeAdapter(
            provider="openrouter",
            error=AIProviderError("Timed out", provider="openrouter", category="timeout"),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: fail_adapter)

        ev_fail = dict(ev1, meta_message_id="mid_in_fail", text="price please", event_timestamp=now + timedelta(seconds=10))
        messenger_automation_service.process_messenger_event(db, ev_fail, enrich_profile=False)
        assert len(meta_sent) == 2  # Meta NOT called!

        fail_msg = db.scalar(
            select(MessengerMessage)
            .where(MessengerMessage.delivery_status == "failed")
            .order_by(MessengerMessage.created_at.desc())
        )
        assert fail_msg is not None
        assert fail_msg.reply_mode == "ai_reply"
        assert "[timeout]" in (fail_msg.error_message or "")

        # Retry on failed AI message with empty body must NOT send blank or fall back
        conv = db.scalar(select(MessengerConversation).where(MessengerConversation.id == in1.conversation_id))
        with pytest.raises(ValueError, match="AI reply generation failed"):
            messenger_automation_service.retry_failed_messenger_message(db, page, conv, fail_msg)

        # 5. 24-hour messaging window restriction blocks AI generation AND Meta send
        old_adapter = _FakeAdapter(
            provider="openrouter",
            result=AIGeneratedReply(text="Should not send", provider="openrouter", model="openai/gpt-4o-mini"),
        )
        monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda key: old_adapter)

        ev_old = {
            "fb_page_id": page.fb_page_id,
            "field": "messages",
            "verb": "message",
            "psid": "psid_old",
            "recipient_id": page.fb_page_id,
            "meta_message_id": "mid_old_1",
            "message_type": "text",
            "text": "price from 30h ago",
            "event_timestamp": now - timedelta(hours=30),
        }
        messenger_automation_service.process_messenger_event(db, ev_old, enrich_profile=False)
        assert len(old_adapter.calls) == 0  # Didn't even call AI outside window
        assert len(meta_sent) == 2  # Meta NOT called

        old_conv = db.scalar(select(MessengerConversation).where(MessengerConversation.psid == "psid_old"))
        old_fail_log = db.scalar(
            select(ReplyLog)
            .join(MessengerMessage, ReplyLog.messenger_message_id == MessengerMessage.id)
            .where(MessengerMessage.conversation_id == old_conv.id)
        )
        assert old_fail_log is not None
        assert old_fail_log.status == "failed"
        assert "[outside_window]" in (old_fail_log.error_message or "")

        # 6. Per-conversation override wins over workspace default (auto_reply override runs keyword rule)
        conv.reply_mode_override = "auto_reply"
        db.commit()
        ev_override_auto = dict(ev1, meta_message_id="mid_in_ov_auto", text="price?", event_timestamp=now + timedelta(seconds=20))
        messenger_automation_service.process_messenger_event(db, ev_override_auto, enrich_profile=False)
        assert len(meta_sent) == 3
        assert meta_sent[2][1] == "AUTO MSG RULE SHOULD NOT BE USED"

        # 7. Per-conversation manual override stops automatic processing
        conv.reply_mode_override = "manual"
        db.commit()
        ev_override_manual = dict(ev1, meta_message_id="mid_in_ov_man", text="price?", event_timestamp=now + timedelta(seconds=25))
        messenger_automation_service.process_messenger_event(db, ev_override_manual, enrich_profile=False)
        assert len(meta_sent) == 3


# ---------------------------------------------------------------------------
# E. Security & Cross-Workspace Isolation
# ---------------------------------------------------------------------------
def test_cross_workspace_credential_and_page_token_isolation(step4_db, monkeypatch):
    meta_calls = []
    monkeypatch.setattr(
        comment_automation_service,
        "reply_to_comment",
        lambda *args, **kwargs: meta_calls.append(("comment", args)),
    )
    monkeypatch.setattr(
        messenger_automation_service,
        "send_messenger_message",
        lambda *args, **kwargs: meta_calls.append(("messenger", args)),
    )

    with step4_db() as db:
        ws_a, _set_a, page_a = _seed_workspace_and_page(
            db,
            name="WS A",
            fb_page_id="pg_a",
            active_provider="gemini",
            comment_mode="ai_reply",
        )
        _add_credential(db, ws_a.id, "gemini", "AIzaWorkspaceAOnlySecret", "gemini-2.0-flash")

        ws_b, set_b, _page_b = _seed_workspace_and_page(
            db,
            name="WS B",
            fb_page_id="pg_b",
            active_provider="gemini",
            comment_mode="ai_reply",
        )

        # Workspace B cannot use Workspace A's credential
        res_b = generate_ai_reply_for_channel(
            db,
            workspace_id=ws_b.id,
            channel="comment",
            user_message="Hello",
            reply_setting=set_b,
        )
        assert res_b.ok is False
        assert res_b.error_category == "missing_credential"

        # Workspace B comment cannot be sent using Workspace A's Page token
        foreign_comment = Comment(
            workspace_id=ws_b.id,
            facebook_page_id=_page_b.id,
            fb_comment_id="foreign_c_1",
            customer_name="User B",
            comment_text="Hello",
            reply_status="pending",
            reply_mode="ai_reply",
        )
        db.add(foreign_comment)
        db.commit()

        blocked_comment = comment_automation_service._send_reply_for_comment(
            db,
            page_a,
            foreign_comment,
            "Should never send",
            mode="ai_reply",
        )
        assert blocked_comment.reply_status == "failed"
        assert "[workspace_mismatch]" in (blocked_comment.error_message or "")

        # Workspace B conversation cannot be sent using Workspace A's Page token
        foreign_conv = MessengerConversation(
            workspace_id=ws_b.id,
            facebook_page_id=_page_b.id,
            fb_thread_id="pg_b:psid_b",
            psid="psid_b",
            customer_name="User B",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add(foreign_conv)
        db.commit()

        blocked_msg = messenger_automation_service._send_outgoing_message(
            db,
            page_a,
            foreign_conv,
            "Should never send",
            original_text="Hi",
            mode="ai_reply",
        )
        assert blocked_msg.delivery_status == "failed"
        assert "[workspace_mismatch]" in (blocked_msg.error_message or "")
        assert meta_calls == []

from datetime import datetime, timezone
import json
import uuid

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.database.base import Base
import app.models  # noqa: F401
from app.models.ai_config import WorkspaceAICredential
from app.models.comment_reply_rule import CommentReplyRule
from app.models.facebook_page import FacebookPage
from app.models.reply_setting import ReplySetting
from app.models.workspace import Workspace
from app.integrations.meta_graph import MetaGraphError
from app.services import ai_reply_service, comment_automation_service
from app.services.ai_providers import AIGeneratedReply


@pytest.fixture()
def post_ctx_db(monkeypatch):
    monkeypatch.setenv("META_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("META_APP_SECRET", "test-app-secret-postctx")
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


class _CaptureAdapter:
    def __init__(self, reply_text="Thanks! This jacket is 1450 BDT."):
        self.calls = []
        self._reply_text = reply_text

    async def generate_reply(self, **kwargs):
        self.calls.append(kwargs)
        return AIGeneratedReply(
            text=self._reply_text,
            provider="gemini",
            model="gemini-2.0-flash",
        )


def _seed(db, *, comment_mode="ai_reply"):
    ws = Workspace(name="PostCtx", slug=f"postctx-{uuid.uuid4().hex[:6]}")
    db.add(ws)
    db.flush()

    db.add(
        ReplySetting(
            workspace_id=ws.id,
            comment_auto_reply=True,
            comment_reply_mode=comment_mode,
            active_ai_provider="gemini",
            comment_ai_instruction="Sound like a real friendly admin.",
        )
    )
    perms = [
        "pages_show_list",
        "pages_read_engagement",
        "pages_read_user_content",
        "pages_manage_engagement",
        "pages_manage_metadata",
    ]
    page = FacebookPage(
        workspace_id=ws.id,
        fb_page_id="pg_ctx_1",
        name="MJ Agent",
        is_connected=True,
        connection_status="connected",
        token_is_valid=True,
        encrypted_page_access_token=encrypt_token("EAAG_FAKE_CTX"),
        granted_permissions=json.dumps(perms),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed"]),
        automation_enabled=True,
    )
    db.add(page)
    db.add(
        WorkspaceAICredential(
            workspace_id=ws.id,
            provider="gemini",
            encrypted_api_key=encrypt_token("AIzaFakePostCtx1234"),
            key_last4="1234",
            selected_model="gemini-2.0-flash",
        )
    )
    db.commit()
    return ws, page


def test_polled_comment_passes_post_caption_and_parent_comment_to_ai(post_ctx_db, monkeypatch):
    adapter = _CaptureAdapter("Vai, black hoodie ta 1450 taka, M/L/XL available ache.")
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: adapter)
    monkeypatch.setattr(
        comment_automation_service,
        "reply_to_comment",
        lambda cid, tok, txt: {"id": f"r_{cid}"},
    )

    with post_ctx_db() as db:
        _, page = _seed(db, comment_mode="ai_reply")
        ev = {
            "fb_page_id": page.fb_page_id,
            "fb_comment_id": "c_ctx_poll",
            "fb_post_id": "post_hoodie_1",
            "post_text": "Winter Black Cotton Hoodie — Price: 1450 BDT, Size: M/L/XL, Free delivery inside Dhaka.",
            "parent_comment_id": "c_parent_1",
            "parent_comment_text": "Is black color still in stock?",
            "verb": "add",
            "sender_id": "u_rahim",
            "sender_name": "Rahim",
            "message": "dam koto vai?",
            "comment_created_at": datetime.now(timezone.utc),
        }
        c = comment_automation_service.process_comment_event(db, ev, enrich_from_meta=False)
        assert c.reply_status == "replied"
        assert "Winter Black Cotton Hoodie" in (c.post_title or "")
        assert len(adapter.calls) == 1
        ctx_text = adapter.calls[0]["context_messages"][0]["content"]
        assert "1450 BDT" in ctx_text
        assert "Is black color still in stock?" in ctx_text
        assert "Rahim" in ctx_text
        assert "Human admin" in adapter.calls[0]["system_instruction"]
        # Guidance must live once in system_instruction, not repeated in user context
        assert "Context guidance:" not in ctx_text


def test_webhook_comment_fetches_post_context_on_demand_and_handles_failure(post_ctx_db, monkeypatch):
    adapter = _CaptureAdapter()
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: adapter)
    monkeypatch.setattr(
        comment_automation_service,
        "reply_to_comment",
        lambda cid, tok, txt: {"id": f"r_{cid}"},
    )

    fetched_posts = []

    def fake_fetch_post(post_id, tok):
        fetched_posts.append(post_id)
        if post_id == "post_fail":
            raise MetaGraphError("Post unavailable", category="temporary_error")
        return {"post_text": "Summer Linen Shirt — 950 BDT"}

    monkeypatch.setattr(comment_automation_service, "fetch_post_context", fake_fetch_post)

    with post_ctx_db() as db:
        _, page = _seed(db, comment_mode="ai_reply")
        ev_ok = {
            "fb_page_id": page.fb_page_id,
            "fb_comment_id": "c_wh_1",
            "fb_post_id": "post_linen",
            "verb": "add",
            "sender_id": "u_1",
            "sender_name": "Sadia",
            "message": "Price please?",
        }
        c1 = comment_automation_service.process_comment_event(db, ev_ok, enrich_from_meta=True)
        assert c1.reply_status == "replied"
        assert fetched_posts == ["post_linen"]
        assert c1.post_title == "Summer Linen Shirt — 950 BDT"
        assert "Summer Linen Shirt — 950 BDT" in adapter.calls[0]["context_messages"][0]["content"]

        # Graceful fallback when post caption fetch fails
        ev_fail = {
            "fb_page_id": page.fb_page_id,
            "fb_comment_id": "c_wh_2",
            "fb_post_id": "post_fail",
            "verb": "add",
            "sender_id": "u_2",
            "sender_name": "Kamal",
            "message": "Nice post!",
        }
        c2 = comment_automation_service.process_comment_event(db, ev_fail, enrich_from_meta=True)
        assert c2.reply_status == "replied"
        assert "unavailable" in adapter.calls[1]["context_messages"][0]["content"]


def test_auto_reply_does_not_fetch_post_context(post_ctx_db, monkeypatch):
    def must_not_call(*args, **kwargs):
        raise AssertionError("fetch_post_context must not run in auto_reply mode")

    monkeypatch.setattr(comment_automation_service, "fetch_post_context", must_not_call)
    monkeypatch.setattr(
        comment_automation_service,
        "reply_to_comment",
        lambda cid, tok, txt: {"id": f"r_{cid}"},
    )

    with post_ctx_db() as db:
        ws, page = _seed(db, comment_mode="auto_reply")
        db.add(
            CommentReplyRule(
                workspace_id=ws.id,
                facebook_page_id=page.id,
                name="Price",
                keyword="price",
                reply_text="Check inbox!",
                is_enabled=True,
            )
        )
        db.commit()

        c = comment_automation_service.process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "fb_comment_id": "c_auto_no_fetch",
                "fb_post_id": "post_x",
                "verb": "add",
                "sender_id": "u_3",
                "sender_name": "User",
                "message": "price?",
            },
            enrich_from_meta=True,
        )
        assert c.reply_status == "replied"


def test_multipage_default_system_prompt_messenger_context_and_1k_tokens(post_ctx_db, monkeypatch):
    from datetime import timedelta
    from app.models.messenger import MessengerConversation, MessengerMessage
    from app.services import messenger_automation_service

    adapter = _CaptureAdapter("Vai, red ta L size e ache ekhono.")
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: adapter)
    monkeypatch.setattr(
        messenger_automation_service,
        "send_messenger_message",
        lambda pid, tok, psid, txt: {"message_id": f"m_{uuid.uuid4().hex[:6]}"},
    )
    monkeypatch.setattr(
        comment_automation_service,
        "reply_to_comment",
        lambda cid, tok, txt: {"id": f"r_{cid}"},
    )

    with post_ctx_db() as db:
        ws, page1 = _seed(db, comment_mode="ai_reply")
        page1.name = "MJ Fashion"
        page1.category = "Clothing Store"
        setting = db.query(ReplySetting).filter_by(workspace_id=ws.id).one()
        setting.messenger_reply_mode = "ai_reply"
        setting.messenger_ai_instruction = "Always answer in natural Bangla."

        perms = [
            "pages_show_list",
            "pages_read_engagement",
            "pages_read_user_content",
            "pages_manage_engagement",
            "pages_manage_metadata",
            "pages_messaging",
        ]
        page1.granted_permissions = json.dumps(perms)
        page1.webhook_subscribed_fields = json.dumps(["feed", "messages"])
        page1.messenger_automation_enabled = True

        page2 = FacebookPage(
            workspace_id=ws.id,
            fb_page_id="pg_ctx_2",
            name="Tech Hub BD",
            category="Electronics Store",
            is_connected=True,
            connection_status="connected",
            token_is_valid=True,
            encrypted_page_access_token=encrypt_token("EAAG_FAKE_CTX2"),
            granted_permissions=json.dumps(perms),
            webhook_subscribed=True,
            webhook_subscribed_fields=json.dumps(["feed", "messages"]),
            automation_enabled=True,
            messenger_automation_enabled=True,
        )
        db.add(page2)
        db.flush()

        # Seed prior Messenger conversation turns on page1
        now = datetime.now(timezone.utc)
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page1.id,
            fb_thread_id="pg_ctx_1:psid_mp",
            psid="psid_mp",
            customer_name="Rana",
            last_customer_message_at=now,
        )
        db.add(conv)
        db.flush()
        db.add_all([
            MessengerMessage(
                workspace_id=ws.id,
                facebook_page_id=page1.id,
                conversation_id=conv.id,
                sender_type="customer",
                body="Red hoodie ache?",
                reply_mode="incoming",
                delivery_status="received",
                event_timestamp=now - timedelta(minutes=2),
            ),
            MessengerMessage(
                workspace_id=ws.id,
                facebook_page_id=page1.id,
                conversation_id=conv.id,
                sender_type="bot",
                body="Ji bhai, red hoodie ache! Kon size lagbe?",
                reply_mode="ai_reply",
                delivery_status="sent",
                event_timestamp=now - timedelta(minutes=1),
            ),
        ])
        db.commit()

        # Messenger AI on MJ Fashion sees prior messages + exact Page name + 1000 tokens
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page1.fb_page_id,
                "verb": "message",
                "psid": "psid_mp",
                "meta_message_id": "mid_mp_new",
                "message_type": "text",
                "text": "L size lagbe",
                "event_timestamp": now,
            },
            enrich_profile=False,
        )
        m_call = adapter.calls[-1]
        assert m_call["max_output_tokens"] == 1000
        assert "MJ Fashion" in m_call["system_instruction"]
        assert "Clothing Store" in m_call["system_instruction"]
        assert "Always answer in natural Bangla." in m_call["system_instruction"]
        assert "Tech Hub BD" not in m_call["system_instruction"]
        assert any("Red hoodie ache?" in t["content"] for t in m_call["context_messages"])
        assert any("Kon size lagbe?" in t["content"] for t in m_call["context_messages"])

        # Comment AI on Tech Hub BD gets Tech Hub BD identity + 1000 tokens
        comment_automation_service.process_comment_event(
            db,
            {
                "fb_page_id": page2.fb_page_id,
                "fb_comment_id": "c_techhub_1",
                "fb_post_id": "p_laptop",
                "post_text": "HP EliteBook 840 G5 - 28,500 BDT",
                "verb": "add",
                "sender_id": "u_tech",
                "sender_name": "Nabil",
                "message": "price?",
            },
            enrich_from_meta=False,
        )
        c_call = adapter.calls[-1]
        assert c_call["max_output_tokens"] == 1000
        assert "Tech Hub BD" in c_call["system_instruction"]
        assert "Electronics Store" in c_call["system_instruction"]
        assert "MJ Fashion" not in c_call["system_instruction"]


def test_gemini_instruction_cached_once_and_updated_only_on_change():
    import asyncio
    import httpx
    from app.services.ai_providers import gemini as gemini_mod
    from app.services.ai_providers.gemini import GeminiAdapter

    gemini_mod._gemini_instruction_cache.clear()
    cache_uploads = []
    generate_payloads = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if request.url.path.endswith("/cachedContents"):
            cache_uploads.append(body)
            return httpx.Response(200, json={"name": f"cachedContents/mj_{len(cache_uploads)}"})
        if ":generateContent" in request.url.path:
            generate_payloads.append(body)
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "হ্যালো ভাই!"}]}}],
                    "usageMetadata": {
                        "promptTokenCount": 50,
                        "candidatesTokenCount": 8,
                        "totalTokenCount": 58,
                        "cachedContentTokenCount": 40,
                    },
                },
            )
        return httpx.Response(404)

    adapter = GeminiAdapter(transport=httpx.MockTransport(handler))
    long_instr_v1 = "Rule: " + ("Reply in natural Bangla and keep replies short. " * 30)
    long_instr_v2 = "Rule: " + ("Reply in natural Bangla with friendly tone. " * 30)

    async def run():
        r1 = await adapter.generate_reply(
            api_key="AIzaCacheTestKey1234",
            model="gemini-2.0-flash",
            user_message="price?",
            system_instruction=long_instr_v1,
        )
        r2 = await adapter.generate_reply(
            api_key="AIzaCacheTestKey1234",
            model="gemini-2.0-flash",
            user_message="delivery?",
            system_instruction=long_instr_v1,
        )
        r3 = await adapter.generate_reply(
            api_key="AIzaCacheTestKey1234",
            model="gemini-2.0-flash",
            user_message="stock?",
            system_instruction=long_instr_v2,
        )
        return r1, r2, r3

    r1, r2, r3 = asyncio.run(run())
    # Uploaded once for v1 (reused on r2!), uploaded again only when v2 changed
    assert len(cache_uploads) == 2
    assert generate_payloads[0]["cachedContent"] == "cachedContents/mj_1"
    assert "system_instruction" not in generate_payloads[0]
    assert generate_payloads[1]["cachedContent"] == "cachedContents/mj_1"
    assert "system_instruction" not in generate_payloads[1]
    assert generate_payloads[2]["cachedContent"] == "cachedContents/mj_2"
    assert "system_instruction" not in generate_payloads[2]
    assert r1.usage.get("cached_tokens") == 40
    assert r2.usage.get("cached_tokens") == 40
    assert r3.usage.get("cached_tokens") == 40
    gemini_mod._gemini_instruction_cache.clear()


def test_shared_ai_profile_context_api_injection_and_isolation(post_ctx_db, monkeypatch):
    from fastapi.testclient import TestClient
    from app.core.security import get_current_user
    from app.database.session import get_db
    from app.main import app as fastapi_app
    from app.models.user import User

    adapter = _CaptureAdapter("Delivery charge inside Dhaka is 60 BDT.")
    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _: adapter)
    monkeypatch.setattr(
        comment_automation_service,
        "reply_to_comment",
        lambda cid, tok, txt: {"id": f"r_{cid}"},
    )

    with post_ctx_db() as db:
        ws_a, page_a = _seed(db, comment_mode="ai_reply")
        ws_b = Workspace(name="Other WS", slug=f"other-{uuid.uuid4().hex[:6]}")
        db.add(ws_b)
        db.flush()
        db.add(ReplySetting(workspace_id=ws_b.id, active_ai_provider="gemini", comment_reply_mode="ai_reply"))
        db.add(
            WorkspaceAICredential(
                workspace_id=ws_b.id,
                provider="gemini",
                encrypted_api_key=encrypt_token("AIzaOtherWsKey1234"),
                key_last4="1234",
                selected_model="gemini-2.0-flash",
            )
        )
        user_a = User(supabase_user_id=uuid.uuid4(), workspace_id=ws_a.id, email="a_prof@ex.com", role="customer")
        db.add(user_a)
        db.commit()

        # Save profile context via API independently
        fastapi_app.dependency_overrides[get_db] = lambda: db
        fastapi_app.dependency_overrides[get_current_user] = lambda: user_a
        try:
            client = TestClient(fastapi_app)
            r_put = client.put(
                "/api/v1/ai/settings",
                json={"ai_profile_context": "Owner: Ayan. Dhaka delivery: 60 BDT. Outside Dhaka: 120 BDT."},
            )
            assert r_put.status_code == 200
            data = r_put.json()
            assert data["ai_profile_context"] == "Owner: Ayan. Dhaka delivery: 60 BDT. Outside Dhaka: 120 BDT."
            assert data["comment_ai_instruction"] == "Sound like a real friendly admin."

            r_get = client.get("/api/v1/ai/settings")
            assert r_get.status_code == 200
            assert "Dhaka delivery: 60 BDT" in r_get.json()["ai_profile_context"]
        finally:
            fastapi_app.dependency_overrides.clear()

        # Comment AI on ws_a receives the profile context
        comment_automation_service.process_comment_event(
            db,
            {
                "fb_page_id": page_a.fb_page_id,
                "fb_comment_id": "c_prof_1",
                "fb_post_id": "p_1",
                "post_text": "Winter collection",
                "verb": "add",
                "sender_id": "u_prof",
                "sender_name": "Hasan",
                "message": "delivery charge koto?",
            },
            enrich_from_meta=False,
        )
        assert "Dhaka delivery: 60 BDT" in adapter.calls[-1]["system_instruction"]
        assert "Sound like a real friendly admin." in adapter.calls[-1]["system_instruction"]

        # Workspace B MUST NOT receive Workspace A's profile context
        res_b = ai_reply_service.generate_ai_reply_for_channel(
            db,
            workspace_id=ws_b.id,
            channel="comment",
            user_message="delivery charge koto?",
            page_name="Other Page",
        )
        assert res_b.ok is True
        assert "Dhaka delivery: 60 BDT" not in adapter.calls[-1]["system_instruction"]

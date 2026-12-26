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
        assert "human like a real Page admin" in ctx_text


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
        assert "not available" in adapter.calls[1]["context_messages"][0]["content"]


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

from datetime import datetime, timezone
import uuid

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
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
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.reply_log import ReplyLog
from app.models.user import User
from app.models.workspace import Workspace


@pytest.fixture()
def s55_db(monkeypatch):
    monkeypatch.setenv("META_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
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


def test_serializers_expose_safe_ai_metadata_without_secrets(s55_db):
    secret_ai_key = "AIzaDoNotLeakStep55Secret9999"
    secret_page_tok = "EAAGDoNotLeakPageToken9999"

    with s55_db() as db:
        ws = Workspace(name="WS55", slug=f"ws55-{uuid.uuid4().hex[:6]}")
        db.add(ws)
        db.flush()

        user = User(
            supabase_user_id=uuid.uuid4(),
            workspace_id=ws.id,
            email="u55@example.com",
            role="customer",
        )
        page = FacebookPage(
            workspace_id=ws.id,
            fb_page_id="pg_55",
            name="Page 55",
            is_connected=True,
            connection_status="connected",
            encrypted_page_access_token=encrypt_token(secret_page_tok),
        )
        db.add_all([user, page])
        db.flush()

        db.add(
            WorkspaceAICredential(
                workspace_id=ws.id,
                provider="gemini",
                encrypted_api_key=encrypt_token(secret_ai_key),
                key_last4="9999",
                selected_model="gemini-2.0-flash",
            )
        )

        comment = Comment(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_comment_id="c_55",
            customer_name="Cust",
            comment_text="Price?",
            reply_status="replied",
            reply_mode="ai_reply",
            ai_provider="gemini",
            ai_model="gemini-2.0-flash",
            reply_text="It is $25.",
            meta_reply_id="meta_r_55",
        )
        conv = MessengerConversation(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            fb_thread_id="pg_55:psid_55",
            psid="psid_55",
            customer_name="Cust DM",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add_all([comment, conv])
        db.flush()

        msg = MessengerMessage(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            conversation_id=conv.id,
            sender_type="bot",
            body="AI reply in DM",
            reply_mode="ai_reply",
            ai_provider="openrouter",
            ai_model="openai/gpt-4o-mini",
            delivery_status="sent",
            meta_message_id="mid_55",
        )
        db.add(msg)
        db.flush()

        log = ReplyLog(
            workspace_id=ws.id,
            facebook_page_id=page.id,
            comment_id=comment.id,
            platform="comment",
            reply_mode="ai_reply",
            ai_provider="gemini",
            ai_model="gemini-2.0-flash",
            customer_name="Cust",
            original_text="Price?",
            generated_reply="It is $25.",
            status="replied",
            meta_reply_id="meta_r_55",
        )
        db.add(log)
        db.commit()

        fastapi_app.dependency_overrides[get_db] = lambda: db
        fastapi_app.dependency_overrides[get_current_user] = lambda: user
        try:
            client = TestClient(fastapi_app)

            r_comments = client.get("/api/v1/comments")
            assert r_comments.status_code == 200
            c_item = r_comments.json()["items"][0]
            assert c_item["ai_provider"] == "gemini"
            assert c_item["ai_model"] == "gemini-2.0-flash"
            assert c_item["meta_reply_id"] == "meta_r_55"

            r_conv = client.get(f"/api/v1/messenger/conversations/{conv.id}")
            assert r_conv.status_code == 200
            m_item = r_conv.json()["messages"][0]
            assert m_item["meta_message_id"] == "mid_55"
            assert m_item["ai_provider"] == "openrouter"
            assert m_item["ai_model"] == "openai/gpt-4o-mini"

            r_logs = client.get("/api/v1/logs")
            assert r_logs.status_code == 200
            l_item = r_logs.json()["items"][0]
            assert l_item["reply_mode"] == "ai_reply"
            assert l_item["ai_provider"] == "gemini"
            assert l_item["ai_model"] == "gemini-2.0-flash"

            combined = r_comments.text + r_conv.text + r_logs.text
            assert secret_ai_key not in combined
            assert secret_page_tok not in combined
            assert "encrypted_api_key" not in combined
            assert "encrypted_page_access_token" not in combined
        finally:
            fastapi_app.dependency_overrides.clear()

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.models import (
    Comment,
    FacebookPage,
    MessengerConversation,
    MessengerMessage,
    ReplyLog,
    ReplySetting,
    Workspace,
    WorkspaceAICredential,
)


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with TestingSession() as db:
        yield db, engine
    Base.metadata.drop_all(bind=engine)


def test_ai_schema_columns_and_unique_constraint(db_session):
    db, engine = db_session
    insp = inspect(engine)

    assert "workspace_ai_credentials" in insp.get_table_names()
    cred_cols = {c["name"] for c in insp.get_columns("workspace_ai_credentials")}
    assert {
        "id",
        "workspace_id",
        "provider",
        "encrypted_api_key",
        "key_last4",
        "selected_model",
        "last_tested_at",
        "last_test_status",
        "last_test_error",
        "created_at",
        "updated_at",
    }.issubset(cred_cols)

    rs_cols = {c["name"] for c in insp.get_columns("reply_settings")}
    assert {
        "active_ai_provider",
        "comment_reply_mode",
        "messenger_reply_mode",
        "comment_ai_instruction",
        "messenger_ai_instruction",
    }.issubset(rs_cols)

    c_cols = {c["name"] for c in insp.get_columns("comments")}
    assert {"reply_mode", "reply_mode_override", "ai_provider", "ai_model"}.issubset(c_cols)

    conv_cols = {c["name"] for c in insp.get_columns("messenger_conversations")}
    assert "reply_mode_override" in conv_cols

    msg_cols = {c["name"] for c in insp.get_columns("messenger_messages")}
    assert {"ai_provider", "ai_model"}.issubset(msg_cols)

    log_cols = {c["name"] for c in insp.get_columns("reply_logs")}
    assert {"reply_mode", "ai_provider", "ai_model"}.issubset(log_cols)

    # Verify defaults & unique constraint on (workspace_id, provider)
    ws = Workspace(name="AI Test WS", slug="ai-test-ws")
    db.add(ws)
    db.flush()

    setting = ReplySetting(workspace_id=ws.id)
    db.add(setting)
    db.flush()
    assert setting.comment_reply_mode == "auto_reply"
    assert setting.messenger_reply_mode == "auto_reply"
    assert setting.active_ai_provider is None

    db.add(
        WorkspaceAICredential(
            workspace_id=ws.id,
            provider="gemini",
            encrypted_api_key="fernet-ciphertext-stub",
            key_last4="a1b2",
            selected_model="gemini-2.5-flash",
            last_tested_at=datetime.now(timezone.utc),
            last_test_status="ok",
        )
    )
    db.commit()

    # Duplicate (workspace_id, provider) must fail
    db.add(
        WorkspaceAICredential(
            workspace_id=ws.id,
            provider="gemini",
            encrypted_api_key="other",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Different provider on same workspace succeeds
    db.add(
        WorkspaceAICredential(
            workspace_id=ws.id,
            provider="xkiro",
            encrypted_api_key="fernet-xkiro-stub",
            key_last4="z9y8",
        )
    )
    db.commit()

    creds = db.scalars(
        select(WorkspaceAICredential).where(WorkspaceAICredential.workspace_id == ws.id)
    ).all()
    assert len(creds) == 2
    assert len(ws.ai_credentials) == 2

    # Verify Comment.reply_mode remains intact alongside new override/AI fields
    page = FacebookPage(workspace_id=ws.id, fb_page_id="P_AI_1", name="Test Page")
    db.add(page)
    db.flush()
    comment = Comment(
        workspace_id=ws.id,
        facebook_page_id=page.id,
        fb_comment_id="C_AI_1",
        customer_name="User",
        comment_text="hi",
        reply_mode="auto",
        reply_mode_override="ai_reply",
        ai_provider="openrouter",
        ai_model="openai/gpt-4o-mini",
    )
    conv = MessengerConversation(
        workspace_id=ws.id,
        facebook_page_id=page.id,
        fb_thread_id="P_AI_1:PSID_1",
        psid="PSID_1",
        customer_name="User",
        reply_mode_override="manual",
    )
    db.add_all([comment, conv])
    db.flush()
    msg = MessengerMessage(
        workspace_id=ws.id,
        facebook_page_id=page.id,
        conversation_id=conv.id,
        sender_type="bot",
        body="hello",
        ai_provider="openai",
        ai_model="gpt-4o-mini",
    )
    log = ReplyLog(
        workspace_id=ws.id,
        facebook_page_id=page.id,
        platform="comment",
        reply_mode="ai_reply",
        ai_provider="openrouter",
        ai_model="openai/gpt-4o-mini",
        customer_name="User",
        original_text="hi",
        status="replied",
    )
    db.add_all([msg, log])
    db.commit()
    assert comment.reply_mode == "auto"
    assert comment.reply_mode_override == "ai_reply"
    assert msg.ai_provider == "openai"
    assert log.reply_mode == "ai_reply"

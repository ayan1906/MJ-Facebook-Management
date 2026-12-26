import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import ai as ai_api
from app.core.config import get_settings
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.main import app as fastapi_app
import app.models  # noqa: F401
from app.models.user import User
from app.models.workspace import Workspace
from app.services.ai_providers import AIGeneratedReply


@pytest.fixture()
def enhancer_env(monkeypatch):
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


class _FakeHelperAdapter:
    def __init__(self, reply_text: str):
        self.reply_text = reply_text
        self.calls = []

    async def generate_reply(self, **kwargs):
        self.calls.append(kwargs)
        return AIGeneratedReply(
            text=self.reply_text,
            provider="xkiro",
            model=kwargs.get("model") or "qwen/qwen3-max:free",
        )


def test_enhance_prompt_missing_key_returns_503(enhancer_env, monkeypatch):
    monkeypatch.setenv("PROMPT_HELPER_API_KEY", "")
    get_settings.cache_clear()

    with enhancer_env() as db:
        ws = Workspace(name="Enh", slug=f"enh-{uuid.uuid4().hex[:6]}")
        db.add(ws)
        db.flush()
        user = User(supabase_user_id=uuid.uuid4(), workspace_id=ws.id, email="e1@ex.com", role="customer")
        db.add(user)
        db.commit()

        fastapi_app.dependency_overrides[get_db] = lambda: db
        fastapi_app.dependency_overrides[get_current_user] = lambda: user
        try:
            client = TestClient(fastapi_app)
            resp = client.post(
                "/api/v1/ai/enhance-prompt",
                json={"target": "comment", "draft_text": "always bangla short reply"},
            )
            assert resp.status_code == 503
        finally:
            fastapi_app.dependency_overrides.clear()


@pytest.mark.parametrize("target", ["profile", "comment", "messenger"])
def test_enhance_prompt_all_targets_and_secret_safety(enhancer_env, monkeypatch, target):
    fake_secret = "sk-xt-fake-helper-secret-9999"
    monkeypatch.setenv("PROMPT_HELPER_API_KEY", fake_secret)
    monkeypatch.setenv("PROMPT_HELPER_PROVIDER", "xkiro")
    monkeypatch.setenv("PROMPT_HELPER_MODEL", "qwen/qwen3-max:free")
    get_settings.cache_clear()

    adapter = _FakeHelperAdapter(f"```\nEnhanced {target} prompt text\n```")
    monkeypatch.setattr(ai_api, "get_provider_adapter", lambda key: adapter)

    with enhancer_env() as db:
        ws = Workspace(name="Enh2", slug=f"enh2-{uuid.uuid4().hex[:6]}")
        db.add(ws)
        db.flush()
        user = User(supabase_user_id=uuid.uuid4(), workspace_id=ws.id, email="e2@ex.com", role="customer")
        db.add(user)
        db.commit()

        fastapi_app.dependency_overrides[get_db] = lambda: db
        fastapi_app.dependency_overrides[get_current_user] = lambda: user
        try:
            client = TestClient(fastapi_app)
            resp = client.post(
                "/api/v1/ai/enhance-prompt",
                json={"target": target, "draft_text": "bangla friendly short replies, price 500"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["target"] == target
            assert body["enhanced_text"] == f"Enhanced {target} prompt text"
            assert fake_secret not in resp.text
            assert adapter.calls[0]["api_key"] == fake_secret
            assert adapter.calls[0]["model"] == "qwen/qwen3-max:free"
            assert adapter.calls[0]["system_instruction"] == ai_api.PROMPT_ENHANCER_META_PROMPTS[target]
        finally:
            fastapi_app.dependency_overrides.clear()

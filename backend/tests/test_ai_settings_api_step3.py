from datetime import datetime, timedelta, timezone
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
from app.core.encryption import decrypt_token
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models.ai_config import WorkspaceAICredential
from app.models.reply_setting import ReplySetting
from app.services.ai_providers.base import AIConnectionTestResult, AIModelInfo, AIProviderError


@pytest.fixture()
def ai_api_env(monkeypatch):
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
            headers={"kid": "k1"},
        )

    yield TestingSessionLocal, make_token

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_credential_save_encrypt_list_update_delete_and_redaction(ai_api_env):
    SessionLocal, make_token = ai_api_env
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ai_owner@example.com')}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    ws_id = uuid.UUID(me.json()["workspace"]["id"])

    raw_key = "sk-proj-ULTRASECRETKEY9876"
    # 1. Save credential
    r_save = client.put(
        "/api/v1/ai/providers/openai",
        json={"api_key": raw_key, "selected_model": "gpt-4o-mini"},
        headers=headers,
    )
    assert r_save.status_code == 200
    body = r_save.json()
    assert body["has_key"] is True
    assert body["key_last4"] == "9876"
    assert body["selected_model"] == "gpt-4o-mini"
    assert raw_key not in r_save.text

    # 2. Verify encrypted at rest in DB
    with SessionLocal() as db:
        cred = db.scalar(
            select(WorkspaceAICredential).where(
                WorkspaceAICredential.workspace_id == ws_id,
                WorkspaceAICredential.provider == "openai",
            )
        )
        assert cred is not None
        assert cred.encrypted_api_key != raw_key
        assert decrypt_token(cred.encrypted_api_key) == raw_key

    # 3. List providers (never leaks raw or encrypted key)
    r_list = client.get("/api/v1/ai/providers", headers=headers)
    assert r_list.status_code == 200
    assert raw_key not in r_list.text
    assert "encrypted_api_key" not in r_list.text
    providers = {p["provider"]: p for p in r_list.json()["items"]}
    assert set(providers.keys()) == {"gemini", "openai", "openrouter", "xkiro"}
    assert providers["openai"]["has_key"] is True
    assert providers["gemini"]["has_key"] is False

    # 4. Update model only (preserves existing encrypted key)
    r_upd_model = client.put(
        "/api/v1/ai/providers/openai",
        json={"selected_model": "gpt-4.1-mini"},
        headers=headers,
    )
    assert r_upd_model.status_code == 200
    assert r_upd_model.json()["selected_model"] == "gpt-4.1-mini"
    assert r_upd_model.json()["key_last4"] == "9876"

    # 5. Update API key
    new_key = "sk-proj-NEWSECRETKEY1111"
    r_upd_key = client.put(
        "/api/v1/ai/providers/openai",
        json={"api_key": new_key},
        headers=headers,
    )
    assert r_upd_key.status_code == 200
    assert r_upd_key.json()["key_last4"] == "1111"
    assert new_key not in r_upd_key.text

    # Activate then delete -> clears active_ai_provider cleanly
    r_act = client.put(
        "/api/v1/ai/settings",
        json={"active_ai_provider": "openai"},
        headers=headers,
    )
    assert r_act.status_code == 200
    assert r_act.json()["active_ai_provider"] == "openai"

    r_del = client.delete("/api/v1/ai/providers/openai", headers=headers)
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True
    assert r_del.json()["active_ai_provider"] is None


def test_model_discovery_and_connection_test_never_auto_activate(ai_api_env, monkeypatch):
    _SessionLocal, make_token = ai_api_env
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ai_test@example.com')}"}
    client.get("/api/v1/auth/me", headers=headers)

    client.put(
        "/api/v1/ai/providers/xkiro",
        json={"api_key": "sk-xkiro-TESTKEY2222", "selected_model": "qwen/qwen3.8-max:free"},
        headers=headers,
    )

    class _FakeAdapter:
        def __init__(self, mode="ok"):
            self.mode = mode

        async def list_models(self, api_key=None):
            if self.mode == "error":
                raise AIProviderError("Rate limited", provider="xkiro", category="rate_limit")
            return [
                AIModelInfo(
                    id="qwen/qwen3.8-max:free",
                    display_name="Qwen 3.8 Max Free",
                    provider="xkiro",
                )
            ]

        async def test_connection(self, api_key, model=None):
            if self.mode == "fail":
                return AIConnectionTestResult(
                    ok=False,
                    provider="xkiro",
                    model=model,
                    message=f"Invalid key {api_key}",
                    latency_ms=42,
                    error_category="invalid_key",
                )
            return AIConnectionTestResult(
                ok=True,
                provider="xkiro",
                model=model,
                message="Connected to xKiro successfully.",
                latency_ms=55,
            )

    monkeypatch.setattr("app.api.v1.ai.get_provider_adapter", lambda _p: _FakeAdapter("ok"))
    r_models = client.get("/api/v1/ai/providers/xkiro/models", headers=headers)
    assert r_models.status_code == 200
    assert r_models.json()["items"][0]["id"] == "qwen/qwen3.8-max:free"

    # Successful test must NOT auto-activate provider
    r_test_ok = client.post("/api/v1/ai/providers/xkiro/test", headers=headers)
    assert r_test_ok.status_code == 200
    assert r_test_ok.json()["ok"] is True
    assert r_test_ok.json()["last_test_status"] == "ok"
    assert client.get("/api/v1/ai/settings", headers=headers).json()["active_ai_provider"] is None

    # Failed test redacts key and does NOT alter active provider
    monkeypatch.setattr("app.api.v1.ai.get_provider_adapter", lambda _p: _FakeAdapter("fail"))
    r_test_fail = client.post("/api/v1/ai/providers/xkiro/test", headers=headers)
    assert r_test_fail.status_code == 200
    assert r_test_fail.json()["ok"] is False
    assert r_test_fail.json()["error_category"] == "invalid_key"
    assert "sk-xkiro-TESTKEY2222" not in r_test_fail.text

    # Error handling during model discovery
    monkeypatch.setattr("app.api.v1.ai.get_provider_adapter", lambda _p: _FakeAdapter("error"))
    r_models_err = client.get("/api/v1/ai/providers/xkiro/models", headers=headers)
    assert r_models_err.status_code == 429

    # xKiro rejects bare model without vendor prefix
    r_bare = client.put(
        "/api/v1/ai/providers/xkiro",
        json={"selected_model": "gpt-4o"},
        headers=headers,
    )
    assert r_bare.status_code == 400


def test_settings_validation_independent_instructions_and_isolation(ai_api_env):
    SessionLocal, make_token = ai_api_env
    client = TestClient(app)

    h_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ws_a@example.com')}"}
    h_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ws_b@example.com')}"}
    ws_a = uuid.UUID(client.get("/api/v1/auth/me", headers=h_a).json()["workspace"]["id"])
    client.get("/api/v1/auth/me", headers=h_b)

    with SessionLocal() as db:
        initial_rs = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == ws_a))
        assert initial_rs is not None
        initial_comment_auto = initial_rs.comment_auto_reply
        initial_messenger_auto = initial_rs.messenger_auto_reply
        initial_default_comment = initial_rs.default_comment_reply
        initial_default_messenger = initial_rs.default_messenger_reply
        initial_delay = initial_rs.reply_delay_seconds

    # Cannot activate provider without saved credential
    r_no_cred = client.put(
        "/api/v1/ai/settings",
        json={"active_ai_provider": "gemini"},
        headers=h_a,
    )
    assert r_no_cred.status_code == 400

    # Reject invalid reply mode
    r_bad_mode = client.put(
        "/api/v1/ai/settings",
        json={"comment_reply_mode": "invalid_mode"},
        headers=h_a,
    )
    assert r_bad_mode.status_code == 400

    # Update Comment instruction independently
    r_c = client.put(
        "/api/v1/ai/settings",
        json={"comment_reply_mode": "ai_reply", "comment_ai_instruction": "Short Bangla comment replies."},
        headers=h_a,
    )
    assert r_c.status_code == 200
    assert r_c.json()["comment_ai_instruction"] == "Short Bangla comment replies."
    assert r_c.json()["messenger_ai_instruction"] == ""
    assert r_c.json()["messenger_reply_mode"] == "auto_reply"

    # Update Messenger instruction independently (preserves Comment instruction)
    r_m = client.put(
        "/api/v1/ai/settings",
        json={"messenger_reply_mode": "manual", "messenger_ai_instruction": "Helpful DM replies."},
        headers=h_a,
    )
    assert r_m.status_code == 200
    assert r_m.json()["comment_ai_instruction"] == "Short Bangla comment replies."
    assert r_m.json()["messenger_ai_instruction"] == "Helpful DM replies."
    assert r_m.json()["comment_reply_mode"] == "ai_reply"
    assert r_m.json()["messenger_reply_mode"] == "manual"

    # Save credential in Workspace A; verify Workspace B cannot see, activate, test, or delete it
    client.put(
        "/api/v1/ai/providers/gemini",
        json={"api_key": "AIzaWorkspaceASecret1234"},
        headers=h_a,
    )
    b_providers = {p["provider"]: p for p in client.get("/api/v1/ai/providers", headers=h_b).json()["items"]}
    assert b_providers["gemini"]["has_key"] is False
    assert client.put("/api/v1/ai/settings", json={"active_ai_provider": "gemini"}, headers=h_b).status_code == 400
    assert client.post("/api/v1/ai/providers/gemini/test", headers=h_b).status_code == 400
    assert client.delete("/api/v1/ai/providers/gemini", headers=h_b).status_code == 404

    # Existing Auto Reply settings on Workspace A remain preserved unchanged
    with SessionLocal() as db:
        rs = db.scalar(select(ReplySetting).where(ReplySetting.workspace_id == ws_a))
        assert rs is not None
        assert rs.comment_auto_reply == initial_comment_auto
        assert rs.messenger_auto_reply == initial_messenger_auto
        assert rs.default_comment_reply == initial_default_comment
        assert rs.default_messenger_reply == initial_default_messenger
        assert rs.reply_delay_seconds == initial_delay

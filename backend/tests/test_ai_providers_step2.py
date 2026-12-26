import asyncio
import json

from cryptography.fernet import Fernet
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.database.base import Base
from app.models import Workspace, WorkspaceAICredential
from app.services.ai_providers import (
    AIProviderError,
    decrypt_workspace_api_key,
    get_provider_adapter,
    sanitize_error_text,
)


def _run(coro):
    return asyncio.run(coro)


def test_unknown_provider_rejected():
    with pytest.raises(AIProviderError) as exc:
        get_provider_adapter("nonexistent")
    assert exc.value.category == "unknown_provider"


def test_gemini_native_headers_system_instruction_and_models():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "displayName": "Gemini 2.5 Flash",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/text-embedding-004",
                            "displayName": "Embedding",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Hello from Gemini!"}]}}
                ],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 4,
                    "totalTokenCount": 14,
                },
            },
        )

    adapter = get_provider_adapter("gemini", transport=httpx.MockTransport(handler))

    models = _run(adapter.list_models(api_key="AIzaFakeKey1234567890"))
    assert len(models) == 1
    assert models[0].id == "gemini-2.5-flash"
    assert "key=" not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "AIzaFakeKey1234567890"

    res = _run(
        adapter.generate_reply(
            api_key="AIzaFakeKey1234567890",
            model="models/gemini-2.5-flash",
            system_instruction="Be concise.",
            user_message="Hi!",
            context_messages=[{"role": "assistant", "content": "Welcome!"}],
        )
    )
    assert res.text == "Hello from Gemini!"
    assert res.provider == "gemini"
    assert res.model == "gemini-2.5-flash"
    assert res.usage == {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14}
    assert captured["body"]["system_instruction"] == {"parts": [{"text": "Be concise."}]}
    assert captured["body"]["contents"][0]["role"] == "model"
    assert captured["body"]["contents"][1]["role"] == "user"


@pytest.mark.parametrize(
    "provider,expected_base,model_id",
    [
        ("openai", "https://api.openai.com/v1", "gpt-4o-mini"),
        ("openrouter", "https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
        ("xkiro", "https://api.xkiro.com/v1", "qwen/qwen3.8-max:free"),
    ],
)
def test_openai_compatible_adapters(provider, expected_base, model_id):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": model_id, "name": model_id}]})
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": model_id,
                "choices": [{"message": {"role": "assistant", "content": f"Reply via {provider}"}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13},
            },
        )

    adapter = get_provider_adapter(provider, transport=httpx.MockTransport(handler))
    models = _run(adapter.list_models(api_key=None if provider == "xkiro" else "sk-testkey123456"))
    assert [m.id for m in models] == [model_id]
    assert captured["url"] == f"{expected_base}/models"
    if provider == "xkiro":
        assert captured["auth"] is None

    res = _run(
        adapter.generate_reply(
            api_key="sk-testkey123456",
            model=model_id,
            system_instruction="Always be polite.",
            user_message="Price?",
        )
    )
    assert res.text == f"Reply via {provider}"
    assert res.provider == provider
    assert res.model == model_id
    assert res.usage["total_tokens"] == 13
    assert captured["auth"] == "Bearer sk-testkey123456"
    assert captured["url"] == f"{expected_base}/chat/completions"
    assert captured["body"]["messages"][0] == {"role": "system", "content": "Always be polite."}
    assert captured["body"]["messages"][1] == {"role": "user", "content": "Price?"}


def test_xkiro_rejects_model_without_vendor_prefix():
    adapter = get_provider_adapter(
        "xkiro",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})),
    )
    with pytest.raises(AIProviderError) as exc:
        _run(adapter.generate_reply(api_key="sk-xkiro-123456", model="gpt-4o", user_message="hi"))
    assert exc.value.category == "model_not_found"


@pytest.mark.parametrize(
    "status_code,body,expected_category",
    [
        (401, {"error": {"message": "Invalid key sk-secretkey99999"}}, "invalid_key"),
        (429, {"error": {"message": "Rate limit hit"}}, "rate_limit"),
        (404, {"error": {"message": "Model does not exist"}}, "model_not_found"),
        (500, {"error": {"message": "Server error"}}, "provider_error"),
    ],
)
def test_error_classification_and_secret_redaction(status_code, body, expected_category):
    secret = "sk-secretkey99999"
    adapter = get_provider_adapter(
        "openai",
        transport=httpx.MockTransport(lambda _r: httpx.Response(status_code, json=body)),
    )
    with pytest.raises(AIProviderError) as exc:
        _run(adapter.generate_reply(api_key=secret, model="gpt-4o-mini", user_message="hi"))
    assert exc.value.category == expected_category
    assert secret not in str(exc.value)
    assert "sk-" not in str(exc.value)


def test_timeout_empty_response_and_malformed_json():
    def timeout_handler(_r):
        raise httpx.ReadTimeout("timed out")

    t_adapter = get_provider_adapter("openai", transport=httpx.MockTransport(timeout_handler))
    with pytest.raises(AIProviderError) as exc_t:
        _run(t_adapter.generate_reply(api_key="sk-12345678", model="gpt-4o-mini", user_message="hi"))
    assert exc_t.value.category == "timeout"

    e_adapter = get_provider_adapter(
        "openrouter",
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})
        ),
    )
    with pytest.raises(AIProviderError) as exc_e:
        _run(e_adapter.generate_reply(api_key="sk-12345678", model="openai/gpt-4o-mini", user_message="hi"))
    assert exc_e.value.category == "empty_response"

    m_adapter = get_provider_adapter(
        "gemini",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="not-json")),
    )
    with pytest.raises(AIProviderError) as exc_m:
        _run(m_adapter.generate_reply(api_key="AIzaKey12345678", model="gemini-2.5-flash", user_message="hi"))
    assert exc_m.value.category == "malformed_response"


def test_test_connection_and_workspace_credential_isolation(monkeypatch):
    monkeypatch.setattr(get_settings(), "meta_token_encryption_key", Fernet.generate_key().decode("utf-8"))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        ws_a = Workspace(name="A", slug="ws-a")
        ws_b = Workspace(name="B", slug="ws-b")
        db.add_all([ws_a, ws_b])
        db.flush()
        db.add(
            WorkspaceAICredential(
                workspace_id=ws_a.id,
                provider="openai",
                encrypted_api_key=encrypt_token("sk-workspace-a-secret"),
                key_last4="cret",
            )
        )
        db.commit()

        cred, key = decrypt_workspace_api_key(db, ws_a.id, "openai")
        assert cred.workspace_id == ws_a.id
        assert key == "sk-workspace-a-secret"

        with pytest.raises(AIProviderError) as exc:
            decrypt_workspace_api_key(db, ws_b.id, "openai")
        assert exc.value.category == "invalid_key"

    ok_adapter = get_provider_adapter(
        "openai",
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        ),
    )
    res_ok = _run(ok_adapter.test_connection(api_key="sk-12345678", model="gpt-4o-mini"))
    assert res_ok.ok is True
    assert res_ok.model == "gpt-4o-mini"

    bad_text = sanitize_error_text("Authorization: Bearer my-super-secret-token-value", secret="my-super-secret-token-value")
    assert "my-super-secret-token-value" not in bad_text
    Base.metadata.drop_all(bind=engine)

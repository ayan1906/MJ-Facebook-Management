import base64
import hashlib
import hmac
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models.webhook_event import MetaWebhookEvent


def _make_signed_request(payload: dict, secret: str) -> str:
    encoded_payload = (
        base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8"))
        .decode("ascii")
        .rstrip("=")
    )
    sig = hmac.new(
        secret.encode("utf-8"),
        encoded_payload.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    encoded_sig = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{encoded_sig}.{encoded_payload}"


@pytest.fixture()
def callback_env(monkeypatch):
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
    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_secret", "test-meta-secret-12345")
    monkeypatch.setattr(settings, "frontend_url", "https://mjfacebookmanagemet.vercel.app")
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)
    monkeypatch.setattr(settings, "meta_comment_sync_enabled", False)
    monkeypatch.setattr(settings, "meta_messenger_sync_enabled", False)

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "settings": settings,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_meta_data_deletion_callback_valid_form_and_idempotent(callback_env):
    client = callback_env["client"]
    SessionLocal = callback_env["SessionLocal"]
    sr = _make_signed_request(
        {"algorithm": "HMAC-SHA256", "issued_at": 1798380000, "user_id": "1234567890"},
        "test-meta-secret-12345",
    )

    r1 = client.post(
        "/api/v1/webhooks/meta/data-deletion",
        data={"signed_request": sr},
    )
    assert r1.status_code == 200
    body = r1.json()
    assert set(body.keys()) == {"url", "confirmation_code"}
    assert body["confirmation_code"].startswith("mj-del-")
    assert body["url"] == f"https://mjfacebookmanagemet.vercel.app/data-deletion?code={body['confirmation_code']}"
    assert "test-meta-secret-12345" not in r1.text
    assert "1234567890" not in r1.text

    # Repeating the exact same signed request is idempotent and returns the same confirmation code.
    r2 = client.post(
        "/api/v1/webhooks/meta/data-deletion",
        data={"signed_request": sr},
    )
    assert r2.status_code == 200
    assert r2.json()["confirmation_code"] == body["confirmation_code"]

    with SessionLocal() as db:
        rows = db.scalars(
            select(MetaWebhookEvent).where(MetaWebhookEvent.field == "data_deletion")
        ).all()
        assert len(rows) == 1
        assert "1234567890" not in rows[0].payload_json


def test_meta_deauthorize_callback_accepts_json_and_records_event(callback_env):
    client = callback_env["client"]
    SessionLocal = callback_env["SessionLocal"]
    sr = _make_signed_request(
        {"algorithm": "HMAC-SHA256", "issued_at": 1798380100, "user_id": "99887766"},
        "test-meta-secret-12345",
    )

    resp = client.post(
        "/api/v1/webhooks/meta/deauthorize",
        json={"signed_request": sr},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "deauthorized"
    assert body["confirmation_code"].startswith("mj-deauth-")
    assert "99887766" not in resp.text

    with SessionLocal() as db:
        rows = db.scalars(
            select(MetaWebhookEvent).where(MetaWebhookEvent.field == "deauthorize")
        ).all()
        assert len(rows) == 1


@pytest.mark.parametrize("endpoint", ["/api/v1/webhooks/meta/deauthorize", "/api/v1/webhooks/meta/data-deletion"])
def test_meta_callbacks_reject_invalid_missing_and_tampered_signed_requests(callback_env, endpoint):
    client = callback_env["client"]

    # Missing body
    assert client.post(endpoint).status_code == 400
    # Malformed signed_request
    assert client.post(endpoint, data={"signed_request": "not-a-signed-request"}).status_code == 400
    # Wrong secret signature
    bad_sig = _make_signed_request(
        {"algorithm": "HMAC-SHA256", "issued_at": 1, "user_id": "42"},
        "wrong-secret",
    )
    assert client.post(endpoint, data={"signed_request": bad_sig}).status_code == 401
    # Unsupported algorithm
    bad_alg = _make_signed_request(
        {"algorithm": "HMAC-SHA1", "issued_at": 1, "user_id": "42"},
        "test-meta-secret-12345",
    )
    assert client.post(endpoint, data={"signed_request": bad_alg}).status_code == 400
    # Missing user_id
    no_user = _make_signed_request(
        {"algorithm": "HMAC-SHA256", "issued_at": 1},
        "test-meta-secret-12345",
    )
    assert client.post(endpoint, data={"signed_request": no_user}).status_code == 400


def test_meta_callbacks_return_503_when_app_secret_missing(callback_env, monkeypatch):
    client = callback_env["client"]
    monkeypatch.setattr(callback_env["settings"], "meta_app_secret", "")
    assert client.post("/api/v1/webhooks/meta/deauthorize", data={"signed_request": "a.b"}).status_code == 503
    assert client.post("/api/v1/webhooks/meta/data-deletion", data={"signed_request": "a.b"}).status_code == 503

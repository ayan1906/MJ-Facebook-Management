from datetime import datetime, timedelta, timezone
import json
from urllib.parse import parse_qs, urlparse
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
from app.core.encryption import decrypt_token, encrypt_token
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models.facebook_page import FacebookPage
from app.models.user import User
from app.models.workspace import Workspace
from app.integrations.meta_graph import MetaGraphError, _classify_meta_error
from app.services.token_health_service import inspect_and_sync_page


def assert_eq(a, b):
    assert a == b
    return False


@pytest.fixture()
def meta_test_env(monkeypatch):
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
    monkeypatch.setattr(settings, "meta_app_id", "test-meta-app-id")
    monkeypatch.setattr(settings, "meta_app_secret", "test-meta-app-secret")
    monkeypatch.setattr(
        settings, "meta_redirect_uri", "http://localhost:8000/api/v1/pages/oauth/meta/callback"
    )
    monkeypatch.setattr(settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:5173")
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)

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
            headers={"kid": "test-key"},
        )

    yield TestingSessionLocal, make_token

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_token_encryption_roundtrip(meta_test_env):
    secret = "EAABsbCS1234567890_SECRET_PAGE_TOKEN"
    encrypted = encrypt_token(secret)
    assert encrypted != secret
    assert secret not in encrypted
    assert decrypt_token(encrypted) == secret


def test_meta_oauth_page_discovery_connection_isolation_and_disconnect(monkeypatch, meta_test_env):
    SessionLocal, make_token = meta_test_env
    client = TestClient(app)

    cust_a_token = make_token(str(uuid.uuid4()), "cust_a@mj.example")
    cust_b_token = make_token(str(uuid.uuid4()), "cust_b@mj.example")

    admin_sub = uuid.uuid4()
    with SessionLocal() as db:
        admin_ws = Workspace(name="MJ Platform Admin", slug="mj-platform-admin", status="active")
        db.add(admin_ws)
        db.flush()
        db.add(
            User(
                workspace_id=admin_ws.id,
                supabase_user_id=admin_sub,
                email="adasr0099@gmail.com",
                role="super_admin",
                status="active",
                is_active=True,
            )
        )
        db.commit()
    admin_token = make_token(str(admin_sub), "adasr0099@gmail.com")

    # 1. Start OAuth
    init_res = client.get(
        "/api/v1/pages/connect/meta",
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    assert init_res.status_code == 200
    auth_url = init_res.json()["authorization_url"]
    state = parse_qs(urlparse(auth_url).query)["state"][0]

    # 2. Invalid state rejected cleanly
    bad_cb = client.get(
        "/api/v1/pages/oauth/meta/callback?code=abc&state=invalid-state",
        follow_redirects=False,
    )
    assert bad_cb.status_code == 302
    assert "oauth=error" in bad_cb.headers["location"]

    # 3. Permission denial handled gracefully
    init_res_2 = client.get(
        "/api/v1/pages/connect/meta",
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    state2 = parse_qs(urlparse(init_res_2.json()["authorization_url"]).query)["state"][0]
    denied_cb = client.get(
        f"/api/v1/pages/oauth/meta/callback?error=access_denied&error_description=User+cancelled&state={state2}",
        follow_redirects=False,
    )
    assert denied_cb.status_code == 302
    assert "oauth=error" in denied_cb.headers["location"]

    # 4. Successful OAuth callback with mocked Meta Graph responses
    exchange_calls = {"short": 0, "long": 0, "debug": 0}

    def fake_short_exchange(_code):
        exchange_calls["short"] += 1
        return {"access_token": "USER_SHORT_TOKEN_123"}

    def fake_long_exchange(short_tok):
        assert short_tok == "USER_SHORT_TOKEN_123"
        exchange_calls["long"] += 1
        return {"access_token": "USER_LONG_TOKEN_123", "expires_in": 5184000}

    def fake_debug_token(_tok):
        exchange_calls["debug"] += 1
        return {
            "app_id": "test-meta-app-id",
            "user_id": "u-1",
            "profile_id": "1001" if exchange_calls["debug"] % 2 == 1 else "1002",
            "type": "PAGE",
            "is_valid": True,
            "expires_at": None,
            "data_access_expires_at": datetime.now(timezone.utc) + timedelta(days=90),
            "issued_at": datetime.now(timezone.utc),
            "scopes": [
                "pages_show_list",
                "pages_read_engagement",
                "pages_read_user_content",
                "pages_manage_engagement",
                "pages_messaging",
                "pages_manage_metadata",
            ],
            "error_code": None,
            "error_subcode": None,
            "error_message": None,
        }

    monkeypatch.setattr("app.api.v1.pages.exchange_code_for_token", fake_short_exchange)
    monkeypatch.setattr(
        "app.api.v1.pages.exchange_for_long_lived_user_token",
        fake_long_exchange,
    )
    monkeypatch.setattr("app.api.v1.pages.debug_access_token", fake_debug_token)
    monkeypatch.setattr(
        "app.api.v1.pages.sync_page_all_webhook_subscriptions",
        lambda _db, page, include_messenger=True: (
            setattr(page, "webhook_subscribed", True)
            or setattr(
                page,
                "webhook_subscribed_fields",
                '["feed", "messages"]' if include_messenger else '["feed"]',
            )
            or (page, None)
        ),
    )
    monkeypatch.setattr(
        "app.api.v1.pages.fetch_user_permissions",
        lambda tok: (
            assert_eq(tok, "USER_LONG_TOKEN_123")
            or {
                "granted": ["pages_show_list", "pages_read_engagement"],
                "declined": ["pages_messaging"],
            }
        ),
    )
    monkeypatch.setattr(
        "app.api.v1.pages.fetch_accessible_pages",
        lambda tok: (
            assert_eq(tok, "USER_LONG_TOKEN_123")
            or [
                {
                    "fb_page_id": "1001",
                    "name": "Alpha Studio",
                    "category": "Retail",
                    "picture_url": "https://example.com/p1.jpg",
                    "tasks": ["MANAGE", "MODERATE"],
                    "access_token": "PAGE_SECRET_TOKEN_1001",
                },
                {
                    "fb_page_id": "1002",
                    "name": "Beta Outlet",
                    "category": "Apparel",
                    "picture_url": None,
                    "tasks": ["MANAGE"],
                    "access_token": "PAGE_SECRET_TOKEN_1002",
                },
            ]
        ),
    )

    ok_cb = client.get(
        f"/api/v1/pages/oauth/meta/callback?code=valid_code&state={state}",
        follow_redirects=False,
    )
    assert ok_cb.status_code == 302
    assert ok_cb.headers["location"].endswith("/pages?oauth=select")
    assert exchange_calls["short"] == 1
    assert exchange_calls["long"] == 1

    # 5. Available pages endpoint returns safe metadata, NO tokens, plus missing permissions
    avail_res = client.get(
        "/api/v1/pages/available",
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    assert avail_res.status_code == 200
    avail_text = json.dumps(avail_res.json())
    assert "PAGE_SECRET_TOKEN" not in avail_text
    assert "USER_SECRET_TOKEN" not in avail_text
    assert avail_res.json()["has_pending_selection"] is True
    assert len(avail_res.json()["pages"]) == 2
    assert any(m["permission"] == "pages_messaging" for m in avail_res.json()["missing_permissions"])

    # 6. Connect multiple selected Pages
    connect_res = client.post(
        "/api/v1/pages/connect",
        json={"page_ids": ["1001", "1002"]},
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    assert connect_res.status_code == 200
    assert "PAGE_SECRET_TOKEN" not in json.dumps(connect_res.json())
    connected = connect_res.json()["connected"]
    assert len(connected) == 2
    page_db_id = connected[0]["id"]

    # Verify token encrypted in DB
    with SessionLocal() as db:
        row = db.scalar(select(FacebookPage).where(FacebookPage.fb_page_id == "1001"))
        assert row is not None
        assert row.encrypted_page_access_token != "PAGE_SECRET_TOKEN_1001"
        assert decrypt_token(row.encrypted_page_access_token) == "PAGE_SECRET_TOKEN_1001"

    # 7. Customer list & Admin list never expose tokens
    list_res = client.get("/api/v1/pages", headers={"Authorization": f"Bearer {cust_a_token}"})
    assert list_res.status_code == 200
    assert "PAGE_SECRET_TOKEN" not in json.dumps(list_res.json())

    admin_pages = client.get(
        "/api/v1/admin/pages",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_pages.status_code == 200
    assert "PAGE_SECRET_TOKEN" not in json.dumps(admin_pages.json())
    assert admin_pages.json()["total"] == 2

    # 8. Cross-workspace isolation: Customer B cannot toggle or disconnect Customer A's page
    assert (
        client.patch(
            f"/api/v1/pages/{page_db_id}/automation",
            json={"automation_enabled": False},
            headers={"Authorization": f"Bearer {cust_b_token}"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/pages/{page_db_id}",
            headers={"Authorization": f"Bearer {cust_b_token}"},
        ).status_code
        == 403
    )

    # 9. Duplicate connection rejection in new OAuth session
    init_dup = client.get(
        "/api/v1/pages/connect/meta",
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    state_dup = parse_qs(urlparse(init_dup.json()["authorization_url"]).query)["state"][0]
    client.get(
        f"/api/v1/pages/oauth/meta/callback?code=c2&state={state_dup}",
        follow_redirects=False,
    )
    dup_res = client.post(
        "/api/v1/pages/connect",
        json={"page_ids": ["1001"]},
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    assert dup_res.status_code == 409

    # 10. Disconnect page clears encrypted token
    disc_res = client.delete(
        f"/api/v1/pages/{page_db_id}",
        headers={"Authorization": f"Bearer {cust_a_token}"},
    )
    assert disc_res.status_code == 200
    assert disc_res.json()["connection_status"] == "disconnected"
    with SessionLocal() as db:
        row = db.scalar(select(FacebookPage).where(FacebookPage.id == uuid.UUID(page_db_id)))
        assert row.encrypted_page_access_token is None


def test_error_classification_never_expires_on_field_bug_or_temp_error():
    assert _classify_meta_error(400, 100, None) == ("invalid_request", False)
    assert _classify_meta_error(503, None, None) == ("temporary_error", False)
    assert _classify_meta_error(429, 4, None) == ("temporary_error", False)
    assert _classify_meta_error(400, 200, None) == ("permission_missing", False)
    assert _classify_meta_error(400, 190, 463) == ("needs_reauth", True)
    assert _classify_meta_error(400, 190, 460) == ("needs_reauth", True)


def test_token_health_states_temp_error_permission_missing_revoked_and_persistence(
    monkeypatch, meta_test_env
):
    SessionLocal, _make_token = meta_test_env
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        ws = Workspace(name="Persist WS", slug="persist-ws", status="active")
        db.add(ws)
        db.flush()
        page = FacebookPage(
            workspace_id=ws.id,
            fb_page_id="2001",
            name="MJ Persistent Test",
            encrypted_page_access_token=encrypt_token("PERSISTENT_PAGE_TOK"),
            connection_status="connected",
            is_connected=True,
            automation_enabled=True,
            connected_at=now,
            last_synced_at=now,
        )
        db.add(page)
        db.commit()
        page_id = page.id

    full_scopes = [
        "pages_show_list",
        "pages_read_engagement",
        "pages_read_user_content",
        "pages_manage_engagement",
        "pages_messaging",
        "pages_manage_metadata",
    ]

    # 1. Temporary Meta outage must NOT mark expired or disconnect
    def raise_temp(_tok):
        raise MetaGraphError("Service unavailable", category="temporary_error", is_auth_error=False)

    monkeypatch.setattr("app.services.token_health_service.debug_access_token", raise_temp)
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        updated, err = inspect_and_sync_page(db, p, include_metadata=True)
        assert err is not None
        assert updated.connection_status == "temporarily_unavailable"
        assert updated.is_connected is True
        assert updated.encrypted_page_access_token is not None

    # 2. Non-auth field bug (#100) during metadata sync must keep status connected
    monkeypatch.setattr(
        "app.services.token_health_service.debug_access_token",
        lambda _tok: {
            "app_id": "test-meta-app-id",
            "profile_id": "2001",
            "type": "PAGE",
            "is_valid": True,
            "expires_at": None,
            "data_access_expires_at": now + timedelta(days=90),
            "issued_at": now,
            "scopes": full_scopes,
            "error_code": None,
            "error_subcode": None,
        },
    )

    def raise_field_bug(_pid, _tok):
        raise MetaGraphError("Nonexisting field", code=100, category="invalid_request", is_auth_error=False)

    monkeypatch.setattr("app.services.token_health_service.fetch_page_metadata", raise_field_bug)
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        updated, err = inspect_and_sync_page(db, p, include_metadata=True)
        assert err is None
        assert updated.connection_status == "connected"
        assert updated.token_is_valid is True

    # 3. Missing permission detected accurately
    monkeypatch.setattr(
        "app.services.token_health_service.debug_access_token",
        lambda _tok: {
            "app_id": "test-meta-app-id",
            "profile_id": "2001",
            "type": "PAGE",
            "is_valid": True,
            "expires_at": None,
            "data_access_expires_at": now + timedelta(days=90),
            "issued_at": now,
            "scopes": ["pages_show_list", "pages_read_engagement"],
            "error_code": None,
            "error_subcode": None,
        },
    )
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        updated, err = inspect_and_sync_page(db, p, include_metadata=False)
        assert err is None
        assert updated.connection_status == "permission_missing"
        assert updated.is_connected is True

    # 4. Revoked token genuinely triggers needs_reauthorization and pauses automation
    monkeypatch.setattr(
        "app.services.token_health_service.debug_access_token",
        lambda _tok: {
            "app_id": "test-meta-app-id",
            "profile_id": "2001",
            "type": "PAGE",
            "is_valid": False,
            "expires_at": None,
            "data_access_expires_at": None,
            "issued_at": now,
            "scopes": [],
            "error_code": 190,
            "error_subcode": 460,
        },
    )
    with SessionLocal() as db:
        p = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
        updated, err = inspect_and_sync_page(db, p, include_metadata=False)
        assert err is not None
        assert updated.connection_status == "needs_reauthorization"
        assert updated.automation_enabled is False
        assert "password changed" in (updated.last_error or "").lower()

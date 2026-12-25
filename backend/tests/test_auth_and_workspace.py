from datetime import datetime, timedelta, timezone
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models.user import User
from app.models.workspace import Workspace


@pytest.fixture()
def test_db():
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
    yield TestingSessionLocal
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def rsa_keys():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


def _make_token(private_key, sub: str, email: str, iss: str, exp_delta_min: int = 15, aud: str = "authenticated"):
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "email": email,
        "aud": aud,
        "iss": iss,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=exp_delta_min)).timestamp()),
        "user_metadata": {"full_name": "Test Owner"},
    }
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": "test-key"})


def test_health_endpoint_is_public(test_db):
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_protected_routes_require_auth(test_db):
    client = TestClient(app)
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/workspaces/current").status_code == 401


def test_jwt_verification_workspace_sync_and_isolation(monkeypatch, test_db, rsa_keys):
    private_key, public_key = rsa_keys
    settings = get_settings()
    supabase_url = settings.supabase_url.rstrip("/") or "https://example.supabase.co"
    issuer = f"{supabase_url}/auth/v1"

    if not settings.supabase_url:
        monkeypatch.setattr(settings, "supabase_url", supabase_url)

    class _FakeSigningKey:
        key = public_key

    class _FakeJWKClient:
        def get_signing_key_from_jwt(self, _token):
            return _FakeSigningKey()

    monkeypatch.setattr("app.core.security._get_jwk_client", lambda _url: _FakeJWKClient())

    client = TestClient(app)
    sub_id = str(uuid.uuid4())
    token = _make_token(private_key, sub=sub_id, email="owner@mj.example", iss=issuer)

    # First authenticated call creates user + default workspace
    res1 = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["user"]["email"] == "owner@mj.example"
    assert body1["user"]["role"] == "customer_admin"
    workspace_id = body1["workspace"]["id"]

    # Repeated call does not create duplicate user or workspace
    res2 = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res2.status_code == 200
    assert res2.json()["workspace"]["id"] == workspace_id

    with test_db() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(Workspace)) == 1

    # Accessing own workspace succeeds
    own_ws = client.get(
        f"/api/v1/workspaces/{workspace_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert own_ws.status_code == 200

    # Accessing another workspace is rejected with 403
    other_id = str(uuid.uuid4())
    other_ws = client.get(
        f"/api/v1/workspaces/{other_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert other_ws.status_code == 403

    # Expired token is rejected with 401
    expired_token = _make_token(
        private_key, sub=sub_id, email="owner@mj.example", iss=issuer, exp_delta_min=-5
    )
    expired_res = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert expired_res.status_code == 401

    # Wrong audience is rejected with 401
    bad_aud_token = _make_token(
        private_key, sub=sub_id, email="owner@mj.example", iss=issuer, aud="anon"
    )
    bad_aud_res = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_aud_token}"}
    )
    assert bad_aud_res.status_code == 401

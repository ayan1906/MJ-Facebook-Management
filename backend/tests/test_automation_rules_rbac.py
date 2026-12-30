import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.messenger import router as messenger_router
from app.api.v1.settings import router as settings_router
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.models import (
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults


@pytest.fixture()
def rbac_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        seed_billing_defaults(db)
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        ws_a = Workspace(name="WS A", slug="ws-a", status="active")
        ws_b = Workspace(name="WS B", slug="ws-b", status="active")
        db.add_all([ws_a, ws_b])
        db.flush()
        db.add_all([
            WorkspaceSubscription(workspace_id=ws_a.id, plan_id=pro.id, status="active", billing_cycle="monthly"),
            WorkspaceSubscription(workspace_id=ws_b.id, plan_id=pro.id, status="active", billing_cycle="monthly"),
        ])

        def make_user(ws_id, role, email):
            u = User(
                workspace_id=ws_id,
                supabase_user_id=uuid.uuid4(),
                email=email,
                full_name=email,
                role="customer_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            db.flush()
            db.add(
                WorkspaceMembership(
                    workspace_id=ws_id,
                    user_id=u.id,
                    role=role,
                    status="active",
                )
            )
            return u.id

        ids = {
            "owner": make_user(ws_a.id, "OWNER", "owner@a.test"),
            "admin": make_user(ws_a.id, "ADMIN", "admin@a.test"),
            "moderator": make_user(ws_a.id, "MODERATOR", "mod@a.test"),
            "viewer": make_user(ws_a.id, "VIEWER", "viewer@a.test"),
            "other_owner": make_user(ws_b.id, "OWNER", "owner@b.test"),
        }
        db.commit()

    app = FastAPI()
    app.include_router(settings_router, prefix="/api/v1")
    app.include_router(messenger_router, prefix="/api/v1")

    def override_get_db():
        with SessionLocal() as db:
            yield db

    active = {"user_id": ids["owner"]}

    def override_user():
        with SessionLocal() as db:
            return db.get(User, active["user_id"])

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user

    yield {"app": app, "client": TestClient(app), "active": active, "ids": ids, "SessionLocal": SessionLocal}
    engine.dispose()


@pytest.mark.parametrize("role_key", ["owner", "admin", "moderator"])
def test_comment_and_messenger_rule_mutations_allowed_for_editors(rbac_env, role_key):
    client = rbac_env["client"]
    rbac_env["active"]["user_id"] = rbac_env["ids"][role_key]

    # Comment rule CRUD
    rc = client.post(
        "/api/v1/settings/rules",
        json={"name": f"C-{role_key}", "keyword": f"kw-{role_key}", "reply_text": "Thanks!"},
    )
    assert rc.status_code == 201
    cid = rc.json()["id"]
    assert client.patch(f"/api/v1/settings/rules/{cid}", json={"is_enabled": False}).status_code == 200
    assert client.delete(f"/api/v1/settings/rules/{cid}").status_code == 200

    # Messenger rule CRUD
    rm = client.post(
        "/api/v1/messenger/rules",
        json={"name": f"M-{role_key}", "keyword": f"mkw-{role_key}", "reply_text": "Hello!"},
    )
    assert rm.status_code == 201
    mid = rm.json()["id"]
    assert client.patch(f"/api/v1/messenger/rules/{mid}", json={"is_enabled": False}).status_code == 200
    assert client.delete(f"/api/v1/messenger/rules/{mid}").status_code == 200


def test_viewer_read_only_and_cross_workspace_denied(rbac_env):
    client = rbac_env["client"]
    active = rbac_env["active"]
    ids = rbac_env["ids"]

    # Owner creates one comment rule and one messenger rule
    active["user_id"] = ids["owner"]
    cid = client.post(
        "/api/v1/settings/rules",
        json={"name": "Owner Comment Rule", "keyword": "price", "reply_text": "DM sent!"},
    ).json()["id"]
    mid = client.post(
        "/api/v1/messenger/rules",
        json={"name": "Owner Messenger Rule", "keyword": "hi", "reply_text": "Welcome!"},
    ).json()["id"]

    # VIEWER retains read access (200), gets 403 on every mutation
    active["user_id"] = ids["viewer"]
    assert client.get("/api/v1/settings/rules").status_code == 200
    assert client.get("/api/v1/messenger/rules").status_code == 200

    assert client.post("/api/v1/settings/rules", json={"name": "V", "keyword": "v", "reply_text": "no"}).status_code == 403
    assert client.patch(f"/api/v1/settings/rules/{cid}", json={"is_enabled": False}).status_code == 403
    assert client.delete(f"/api/v1/settings/rules/{cid}").status_code == 403

    assert client.post("/api/v1/messenger/rules", json={"name": "V", "keyword": "v", "reply_text": "no"}).status_code == 403
    assert client.patch(f"/api/v1/messenger/rules/{mid}", json={"is_enabled": False}).status_code == 403
    assert client.delete(f"/api/v1/messenger/rules/{mid}").status_code == 403

    # Cross-workspace OWNER cannot edit or delete WS A's rules (403)
    active["user_id"] = ids["other_owner"]
    assert client.get("/api/v1/settings/rules").json()["items"] == []
    assert client.get("/api/v1/messenger/rules").json()["items"] == []
    assert client.patch(f"/api/v1/settings/rules/{cid}", json={"is_enabled": False}).status_code == 403
    assert client.delete(f"/api/v1/settings/rules/{cid}").status_code == 403
    assert client.patch(f"/api/v1/messenger/rules/{mid}", json={"is_enabled": False}).status_code == 403
    assert client.delete(f"/api/v1/messenger/rules/{mid}").status_code == 403


def test_unauthenticated_requests_rejected(rbac_env):
    unauth_app = FastAPI()
    unauth_app.include_router(settings_router, prefix="/api/v1")
    unauth_app.include_router(messenger_router, prefix="/api/v1")
    unauth_client = TestClient(unauth_app)
    dummy_id = str(uuid.uuid4())

    assert unauth_client.get("/api/v1/settings/rules").status_code == 401
    assert unauth_client.post("/api/v1/settings/rules", json={"name": "x", "keyword": "x", "reply_text": "x"}).status_code == 401
    assert unauth_client.patch(f"/api/v1/settings/rules/{dummy_id}", json={"is_enabled": False}).status_code == 401
    assert unauth_client.delete(f"/api/v1/settings/rules/{dummy_id}").status_code == 401

    assert unauth_client.get("/api/v1/messenger/rules").status_code == 401
    assert unauth_client.post("/api/v1/messenger/rules", json={"name": "x", "keyword": "x", "reply_text": "x"}).status_code == 401
    assert unauth_client.patch(f"/api/v1/messenger/rules/{dummy_id}", json={"is_enabled": False}).status_code == 401
    assert unauth_client.delete(f"/api/v1/messenger/rules/{dummy_id}").status_code == 401

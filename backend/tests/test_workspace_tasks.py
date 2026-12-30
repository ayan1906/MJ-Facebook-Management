import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.tasks import router as tasks_router
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.models import User, Workspace, WorkspaceMembership


@pytest.fixture()
def tasks_env():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        ws_a = Workspace(name="WS A", slug="ws-a", status="active")
        ws_b = Workspace(name="WS B", slug="ws-b", status="active")
        db.add_all([ws_a, ws_b])
        db.flush()

        owner_a = User(
            workspace_id=ws_a.id,
            supabase_user_id=uuid.uuid4(),
            email="owner-a@test.local",
            full_name="Owner A",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        viewer_a = User(
            workspace_id=ws_a.id,
            supabase_user_id=uuid.uuid4(),
            email="viewer-a@test.local",
            full_name="Viewer A",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        owner_b = User(
            workspace_id=ws_b.id,
            supabase_user_id=uuid.uuid4(),
            email="owner-b@test.local",
            full_name="Owner B",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        db.add_all([owner_a, viewer_a, owner_b])
        db.flush()

        db.add(
            WorkspaceMembership(
                workspace_id=ws_a.id,
                user_id=owner_a.id,
                role="OWNER",
                status="active",
            )
        )
        db.add(
            WorkspaceMembership(
                workspace_id=ws_a.id,
                user_id=viewer_a.id,
                role="VIEWER",
                status="active",
            )
        )
        db.add(
            WorkspaceMembership(
                workspace_id=ws_b.id,
                user_id=owner_b.id,
                role="OWNER",
                status="active",
            )
        )
        db.commit()
        ids = {
            "ws_a": ws_a.id,
            "ws_b": ws_b.id,
            "owner_a": owner_a.id,
            "viewer_a": viewer_a.id,
            "owner_b": owner_b.id,
        }

    app = FastAPI()
    app.include_router(tasks_router, prefix="/api/v1")
    active = {"user_id": ids["owner_a"]}

    def override_get_db():
        with SessionLocal() as db:
            yield db

    def override_user():
        with SessionLocal() as db:
            return db.get(User, active["user_id"])

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user

    yield {"client": TestClient(app), "active": active, "ids": ids}
    engine.dispose()


def test_task_crud_completion_and_workspace_isolation(tasks_env):
    client = tasks_env["client"]
    active = tasks_env["active"]
    ids = tasks_env["ids"]

    # Create task assigned to Owner A
    r_create = client.post(
        "/api/v1/tasks",
        json={
            "title": "Reply to wholesale inquiry",
            "description": "Confirm Dhaka delivery charge",
            "priority": "high",
            "assignee_user_id": str(ids["owner_a"]),
            "related_customer": "Karim Traders",
            "due_date": "2026-12-31",
        },
    )
    assert r_create.status_code == 201
    task = r_create.json()
    task_id = task["id"]
    assert task["status"] == "todo"
    assert task["assignee_name"] == "Owner A"
    assert task["completed_at"] is None

    # Cannot assign a user from another workspace (403)
    assert (
        client.post(
            "/api/v1/tasks",
            json={"title": "Cross-WS", "assignee_user_id": str(ids["owner_b"])},
        ).status_code
        == 403
    )

    # Move to completed -> sets completed_at; move back -> clears completed_at
    r_done = client.patch(f"/api/v1/tasks/{task_id}", json={"status": "completed"})
    assert r_done.status_code == 200
    assert r_done.json()["completed_at"] is not None

    r_reopen = client.patch(f"/api/v1/tasks/{task_id}", json={"status": "in_progress"})
    assert r_reopen.status_code == 200
    assert r_reopen.json()["completed_at"] is None

    # Invalid priority/status rejected (400)
    assert client.post("/api/v1/tasks", json={"title": "Bad", "priority": "urgent"}).status_code == 400
    assert client.patch(f"/api/v1/tasks/{task_id}", json={"status": "archived"}).status_code == 400

    # VIEWER can read, cannot create/update/delete (403)
    active["user_id"] = ids["viewer_a"]
    assert client.get("/api/v1/tasks").status_code == 200
    assert client.post("/api/v1/tasks", json={"title": "Blocked"}).status_code == 403
    assert client.patch(f"/api/v1/tasks/{task_id}", json={"status": "todo"}).status_code == 403
    assert client.delete(f"/api/v1/tasks/{task_id}").status_code == 403

    # Workspace B cannot see, edit, or delete Workspace A's task
    active["user_id"] = ids["owner_b"]
    assert client.get("/api/v1/tasks").json()["items"] == []
    assert client.patch(f"/api/v1/tasks/{task_id}", json={"status": "completed"}).status_code == 404
    assert client.delete(f"/api/v1/tasks/{task_id}").status_code == 404

    # Owner A deletes cleanly
    active["user_id"] = ids["owner_a"]
    assert client.delete(f"/api/v1/tasks/{task_id}").status_code == 200
    assert client.get("/api/v1/tasks").json()["items"] == []

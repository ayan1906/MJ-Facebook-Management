from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import threading
import uuid
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.database.base import Base
from app.integrations.meta_graph import MetaGraphError
from app.models import (
    FacebookPage,
    ScheduledPost,
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults
from app.services.usage_service import increment_usage
from app.workers import scheduled_post_worker as worker


@pytest.fixture()
def worker_env(tmp_path, monkeypatch):
    """Isolated file-backed WAL SQLite DB supporting concurrent worker threads."""
    db_path = tmp_path / "worker_test.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 15},
        poolclass=QueuePool,
        pool_size=6,
        max_overflow=6,
    )
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL;")
        conn.exec_driver_sql("PRAGMA busy_timeout=15000;")

    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        seed_billing_defaults(db)

    settings = get_settings()
    monkeypatch.setattr(
        settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8")
    )

    def create_workspace_and_page(
        *,
        name: str = "Worker Brand",
        plan_slug: str = "pro",
        granted_permissions: str | None = None,
        token_is_valid: bool | None = True,
        connection_status: str = "connected",
        is_connected: bool = True,
        ws_status: str = "active",
    ):
        perms = (
            granted_permissions
            if granted_permissions is not None
            else json.dumps(["pages_show_list", "pages_manage_posts"])
        )
        raw_token = f"EAAB_WORKER_SECRET_{uuid.uuid4().hex[:8]}"
        with SessionLocal() as db:
            ws = Workspace(name=name, slug=f"ws-{uuid.uuid4().hex[:8]}", status=ws_status)
            db.add(ws)
            db.flush()
            user = User(
                workspace_id=ws.id,
                supabase_user_id=uuid.uuid4(),
                email=f"owner-{uuid.uuid4().hex[:6]}@mj.test",
                full_name=name,
                role="customer_admin",
                status="active",
                is_active=True,
            )
            db.add(user)
            if plan_slug != "free":
                plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == plan_slug))
                now = datetime.now(timezone.utc)
                db.add(
                    WorkspaceSubscription(
                        workspace_id=ws.id,
                        plan_id=plan.id,
                        status="active",
                        billing_cycle="monthly",
                        starts_at=now - timedelta(days=1),
                        expires_at=now + timedelta(days=29),
                    )
                )
            page = FacebookPage(
                workspace_id=ws.id,
                connected_by_user_id=user.id,
                fb_page_id=f"fb_{uuid.uuid4().hex[:10]}",
                name=f"{name} Page",
                encrypted_page_access_token=encrypt_token(raw_token),
                granted_permissions=perms,
                connection_status=connection_status,
                is_connected=is_connected,
                token_is_valid=token_is_valid,
            )
            db.add(page)
            db.commit()
            return {
                "workspace_id": ws.id,
                "user_id": user.id,
                "page_id": page.id,
                "fb_page_id": page.fb_page_id,
                "raw_token": raw_token,
            }

    def create_post(
        *,
        workspace_id: uuid.UUID,
        page_id: uuid.UUID | None,
        user_id: uuid.UUID,
        scheduled_for: datetime,
        content: str = "Scheduled hello",
        media_url: str | None = None,
        status: str = "scheduled",
        attempt_count: int = 0,
        next_retry_at: datetime | None = None,
        locked_at: datetime | None = None,
        locked_by: str | None = None,
    ) -> uuid.UUID:
        with SessionLocal() as db:
            post = ScheduledPost(
                workspace_id=workspace_id,
                facebook_page_id=page_id,
                created_by_user_id=user_id,
                content=content,
                media_url=media_url,
                scheduled_for=scheduled_for,
                status=status,
                attempt_count=attempt_count,
                next_retry_at=next_retry_at,
                locked_at=locked_at,
                locked_by=locked_by,
            )
            db.add(post)
            db.commit()
            return post.id

    yield {
        "SessionLocal": SessionLocal,
        "create_ws_page": create_workspace_and_page,
        "create_post": create_post,
    }
    engine.dispose()


def test_due_post_published_and_future_post_excluded(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    due_text = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=2),
        content="Text post",
    )
    due_image = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=10),
        content="Image post",
        media_url="https://cdn.example.com/photo.png",
    )
    due_link = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now,
        content="Link post",
        media_url="https://example.com/campaign-page",
    )
    future_id = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now + timedelta(minutes=30),
        content="Future post",
    )
    draft_id = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(hours=1),
        content="Draft post",
        status="draft",
    )

    calls = []

    def fake_publish(fb_page_id, token, *, message, link=None, image_url=None):
        calls.append({"fb_page_id": fb_page_id, "message": message, "link": link, "image_url": image_url})
        return {"meta_post_id": f"{fb_page_id}_{len(calls)}", "raw_id": str(len(calls))}

    monkeypatch.setattr(worker, "publish_facebook_page_post", fake_publish)

    stats = worker.run_worker_cycle(SessionLocal, worker_id="w1", now=now)
    assert stats == {"recovered": 0, "claimed": 3, "published": 3, "retried": 0, "failed": 0, "needs_review": 0}
    assert len(calls) == 3

    assert calls[0]["image_url"] is None and calls[0]["link"] is None
    assert calls[1]["image_url"] == "https://cdn.example.com/photo.png" and calls[1]["link"] is None
    assert calls[2]["image_url"] is None and calls[2]["link"] == "https://example.com/campaign-page"

    with SessionLocal() as db:
        for idx, pid in enumerate([due_text, due_image, due_link], start=1):
            p = db.get(ScheduledPost, pid)
            assert p.status == "published"
            assert p.meta_post_id == f"{ctx['fb_page_id']}_{idx}"
            assert p.published_at is not None
            assert p.locked_by is None
            assert p.locked_at is None
        assert db.get(ScheduledPost, future_id).status == "scheduled"
        assert db.get(ScheduledPost, draft_id).status == "draft"


def test_two_concurrent_workers_never_duplicate_publish(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    post_ids = [
        worker_env["create_post"](
            workspace_id=ctx["workspace_id"],
            page_id=ctx["page_id"],
            user_id=ctx["user_id"],
            scheduled_for=now - timedelta(minutes=1),
            content=f"Concurrent post {i}",
        )
        for i in range(6)
    ]

    lock = threading.Lock()
    published_messages = []

    def fake_publish(fb_page_id, _token, *, message, link=None, image_url=None):
        with lock:
            published_messages.append(message)
        return {"meta_post_id": f"{fb_page_id}_{len(published_messages)}", "raw_id": "ok"}

    monkeypatch.setattr(worker, "publish_facebook_page_post", fake_publish)

    def run_one(wid: str):
        return worker.run_worker_cycle(SessionLocal, worker_id=wid, batch_size=10, now=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(run_one, "worker-A")
        f2 = pool.submit(run_one, "worker-B")
        s1, s2 = f1.result(), f2.result()

    assert s1["claimed"] + s2["claimed"] == 6
    assert s1["published"] + s2["published"] == 6
    assert len(published_messages) == 6
    assert len(set(published_messages)) == 6
    with SessionLocal() as db:
        for pid in post_ids:
            assert db.get(ScheduledPost, pid).status == "published"


def test_transient_retry_with_backoff_and_max_attempts(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    t0 = datetime.now(timezone.utc)

    pid = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=t0 - timedelta(seconds=1),
        content="Transient test",
    )

    monkeypatch.setattr(
        worker,
        "publish_facebook_page_post",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            MetaGraphError("Temporary Meta outage", code=2, category="temporary_error")
        ),
    )

    # Attempt 1 -> scheduled with 30s backoff
    s1 = worker.run_worker_cycle(SessionLocal, worker_id="w1", max_attempts=3, now=t0)
    assert s1["retried"] == 1
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid)
        assert p.status == "scheduled"
        assert p.attempt_count == 1
        assert p.next_retry_at is not None

    # Before backoff elapses -> not claimed
    s_early = worker.run_worker_cycle(SessionLocal, worker_id="w1", max_attempts=3, now=t0 + timedelta(seconds=15))
    assert s_early["claimed"] == 0

    # Attempt 2 -> scheduled with 60s backoff
    s2 = worker.run_worker_cycle(SessionLocal, worker_id="w1", max_attempts=3, now=t0 + timedelta(seconds=31))
    assert s2["retried"] == 1
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid)
        assert p.status == "scheduled"
        assert p.attempt_count == 2

    # Attempt 3 (max_attempts reached) -> permanent failed
    s3 = worker.run_worker_cycle(SessionLocal, worker_id="w1", max_attempts=3, now=t0 + timedelta(seconds=95))
    assert s3["failed"] == 1
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid)
        assert p.status == "failed"
        assert p.attempt_count == 3
        assert p.next_retry_at is None


def test_ambiguous_timeout_and_stale_lease_move_to_needs_review(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid_timeout = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=1),
        content="Timeout post",
    )
    pid_stale = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=15),
        content="Stale worker post",
        status="publishing",
        attempt_count=1,
        locked_at=now - timedelta(minutes=10),
        locked_by="crashed-worker",
    )

    calls = 0

    def timeout_publish(*_a, **_kw):
        nonlocal calls
        calls += 1
        raise MetaGraphError("Timed out waiting for Meta", category="ambiguous_timeout")

    monkeypatch.setattr(worker, "publish_facebook_page_post", timeout_publish)

    stats = worker.run_worker_cycle(SessionLocal, worker_id="w1", lease_seconds=300, now=now)
    assert stats["recovered"] == 1
    assert stats["needs_review"] == 1
    assert calls == 1

    # Subsequent cycle must NOT auto-retry either needs_review post
    stats2 = worker.run_worker_cycle(SessionLocal, worker_id="w1", lease_seconds=300, now=now + timedelta(hours=1))
    assert stats2["claimed"] == 0
    assert calls == 1

    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_timeout).status == "needs_review"
        assert db.get(ScheduledPost, pid_stale).status == "needs_review"


def test_permanent_permission_expiry_and_workspace_isolation(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ws_a = worker_env["create_ws_page"](name="WS A")
    ws_b = worker_env["create_ws_page"](name="WS B")
    ws_expired = worker_env["create_ws_page"](name="WS Expired", token_is_valid=False)
    ws_noperm = worker_env["create_ws_page"](
        name="WS NoPerm", granted_permissions=json.dumps(["pages_show_list"])
    )
    now = datetime.now(timezone.utc)

    pid_cross = worker_env["create_post"](
        workspace_id=ws_a["workspace_id"],
        page_id=ws_b["page_id"],  # Cross-workspace page ID must be blocked
        user_id=ws_a["user_id"],
        scheduled_for=now - timedelta(minutes=1),
    )
    pid_expired = worker_env["create_post"](
        workspace_id=ws_expired["workspace_id"],
        page_id=ws_expired["page_id"],
        user_id=ws_expired["user_id"],
        scheduled_for=now - timedelta(minutes=1),
    )
    pid_noperm = worker_env["create_post"](
        workspace_id=ws_noperm["workspace_id"],
        page_id=ws_noperm["page_id"],
        user_id=ws_noperm["user_id"],
        scheduled_for=now - timedelta(minutes=1),
    )
    pid_meta_perm = worker_env["create_post"](
        workspace_id=ws_a["workspace_id"],
        page_id=ws_a["page_id"],
        user_id=ws_a["user_id"],
        scheduled_for=now - timedelta(minutes=1),
    )

    monkeypatch.setattr(
        worker,
        "publish_facebook_page_post",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            MetaGraphError("Missing permission", code=200, category="permission_missing")
        ),
    )

    stats = worker.run_worker_cycle(SessionLocal, worker_id="w1", now=now)
    assert stats["failed"] == 4
    assert stats["retried"] == 0

    with SessionLocal() as db:
        for pid in (pid_cross, pid_expired, pid_noperm, pid_meta_perm):
            p = db.get(ScheduledPost, pid)
            assert p.status == "failed"
            assert ws_a["raw_token"] not in (p.error_message or "")
            assert ws_b["raw_token"] not in (p.error_message or "")


def test_usage_quota_blocks_over_limit_without_double_charging(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"](plan_slug="free")
    now = datetime.now(timezone.utc)

    # Free plan scheduled_posts limit is 10. Simulate 11 already consumed (e.g. after downgrade).
    with SessionLocal() as db:
        increment_usage(db, ctx["workspace_id"], "scheduled_posts", amount=11, now=now, commit=True)

    pid = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=1),
    )

    called = False

    def should_not_call(*_a, **_kw):
        nonlocal called
        called = True
        return {"meta_post_id": "nope"}

    monkeypatch.setattr(worker, "publish_facebook_page_post", should_not_call)

    stats = worker.run_worker_cycle(SessionLocal, worker_id="w1", now=now)
    assert stats["failed"] == 1
    assert called is False
    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid).status == "failed"
        assert "limit" in (db.get(ScheduledPost, pid).error_message or "").lower()


def test_asia_dhaka_naive_timestamp_and_graceful_shutdown(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    dhaka = ZoneInfo("Asia/Dhaka")

    # Naive timestamp 10 minutes in the past in UTC -> should still be due safely
    pid_due = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=(datetime.now(dhaka) - timedelta(minutes=10)).astimezone(timezone.utc).replace(tzinfo=None),
    )
    monkeypatch.setattr(
        worker,
        "publish_facebook_page_post",
        lambda fb_page_id, *_a, **_kw: {"meta_post_id": f"{fb_page_id}_ok"},
    )

    stop = threading.Event()

    def stop_soon():
        stop.wait(0.05)
        stop.set()

    stopper = threading.Thread(target=stop_soon, daemon=True)
    stopper.start()
    worker.run_worker_forever(
        stop,
        session_factory=SessionLocal,
        poll_seconds=5,
        worker_id="graceful-worker",
    )
    stopper.join(timeout=2)

    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_due).status == "published"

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
            MetaGraphError("Meta rate limit reached", code=4, category="temporary_error")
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


def test_two_workers_claiming_single_post_only_one_wins(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=30),
        content="Single post race",
    )

    publish_calls = 0
    lock = threading.Lock()

    def fake_publish(fb_page_id, *_a, **_kw):
        nonlocal publish_calls
        with lock:
            publish_calls += 1
        return {"meta_post_id": f"{fb_page_id}_single_ok", "raw_id": "single_ok"}

    monkeypatch.setattr(worker, "publish_facebook_page_post", fake_publish)

    def run_one(wid: str):
        return worker.run_worker_cycle(SessionLocal, worker_id=wid, batch_size=5, now=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(run_one, "worker-1")
        f2 = pool.submit(run_one, "worker-2")
        s1, s2 = f1.result(), f2.result()

    assert s1["claimed"] + s2["claimed"] == 1
    assert s1["published"] + s2["published"] == 1
    assert publish_calls == 1
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid)
        assert p.status == "published"
        assert p.attempt_count == 1
        assert p.meta_post_id == f"{ctx['fb_page_id']}_single_ok"


def test_worker_restart_during_publishing_and_null_locked_at_recovery(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    # Simulate worker crash leaving active lock (within lease window)
    pid_active = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=2),
        content="In-flight before restart",
        status="publishing",
        attempt_count=1,
        locked_at=now - timedelta(seconds=60),
        locked_by="old-worker-before-restart",
    )
    # Simulate orphaned publishing row whose locked_at was lost with old updated_at
    pid_null_lock = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=20),
        content="Null lock orphan",
        status="publishing",
        attempt_count=1,
        locked_at=None,
        locked_by="lost-worker",
    )
    with SessionLocal() as db:
        p_null = db.get(ScheduledPost, pid_null_lock)
        p_null.updated_at = now - timedelta(minutes=10)
        db.commit()

    calls = 0

    def never_publish(*_a, **_kw):
        nonlocal calls
        calls += 1
        return {"meta_post_id": "should_not_happen"}

    monkeypatch.setattr(worker, "publish_facebook_page_post", never_publish)

    # Restarted worker sees active lock (not expired) and recovers only null-lock orphan
    s1 = worker.run_worker_cycle(SessionLocal, worker_id="restarted-worker", lease_seconds=300, now=now)
    assert s1["recovered"] == 1
    assert s1["claimed"] == 0
    assert calls == 0
    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_active).status == "publishing"
        assert db.get(ScheduledPost, pid_null_lock).status == "needs_review"

    # Once active lock expires, restarted worker moves it to needs_review without re-publishing
    s2 = worker.run_worker_cycle(
        SessionLocal,
        worker_id="restarted-worker",
        lease_seconds=300,
        now=now + timedelta(minutes=6),
    )
    assert s2["recovered"] == 1
    assert s2["claimed"] == 0
    assert calls == 0
    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_active).status == "needs_review"


def test_connect_error_retries_but_read_timeout_needs_review(worker_env, monkeypatch):
    import httpx
    from app.integrations import meta_graph

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid_connect = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=10),
        content="Connect error before dispatch",
    )
    pid_read_timeout = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=5),
        content="Read timeout after dispatch",
    )

    class FakeClient:
        def post(self, _url, data=None):
            if data and data.get("message") == "Connect error before dispatch":
                raise httpx.ConnectError("DNS/connect refused before dispatch")
            raise httpx.ReadTimeout("Socket timed out after sending request")

    monkeypatch.setattr(meta_graph, "_get_shared_http_client", lambda: FakeClient())

    stats = worker.run_worker_cycle(SessionLocal, worker_id="net-worker", max_attempts=3, now=now)
    assert stats["retried"] == 1
    assert stats["needs_review"] == 1

    with SessionLocal() as db:
        p_conn = db.get(ScheduledPost, pid_connect)
        p_read = db.get(ScheduledPost, pid_read_timeout)
        assert p_conn.status == "scheduled"
        assert p_conn.attempt_count == 1
        assert p_conn.next_retry_at is not None
        assert p_read.status == "needs_review"
        assert p_read.attempt_count == 1
        assert p_read.next_retry_at is None


def test_meta_success_followed_by_local_db_failure(worker_env, monkeypatch, caplog):
    import logging
    from sqlalchemy.exc import OperationalError

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid_retry_ok = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=10),
        content="DB blip once",
    )
    pid_both_fail = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=5),
        content="DB down twice",
    )

    # Case 1: first finalize commit fails, single retry succeeds and stores meta_post_id
    with SessionLocal() as db:
        assert worker.claim_due_posts(db, worker_id="db-w1", batch_size=2, now=now) == [pid_retry_ok, pid_both_fail]

    original_finalize = worker._finalize_post
    attempts_ok = 0

    def fail_once_finalize(db, post, **kwargs):
        nonlocal attempts_ok
        attempts_ok += 1
        if attempts_ok == 1:
            raise OperationalError("UPDATE", {}, Exception("transient db drop"))
        return original_finalize(db, post, **kwargs)

    monkeypatch.setattr(worker, "_finalize_post", fail_once_finalize)
    monkeypatch.setattr(
        worker,
        "publish_facebook_page_post",
        lambda *_a, **_kw: {"meta_post_id": "fb_recovered_123", "raw_id": "123"},
    )
    with SessionLocal() as db:
        out = worker.process_claimed_post(db, pid_retry_ok, worker_id="db-w1", now=now)
    assert out == "published"
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid_retry_ok)
        assert p.status == "published"
        assert p.meta_post_id == "fb_recovered_123"
        assert p.published_at is not None

    # Case 2: both finalize commits fail -> logs CRITICAL with meta_post_id and stays publishing (never auto-retried)
    def always_fail_finalize(*_a, **_kw):
        raise OperationalError("UPDATE", {}, Exception("db unavailable"))

    monkeypatch.setattr(worker, "_finalize_post", always_fail_finalize)
    monkeypatch.setattr(
        worker,
        "publish_facebook_page_post",
        lambda *_a, **_kw: {"meta_post_id": "fb_orphan_999", "raw_id": "999"},
    )
    with caplog.at_level(logging.CRITICAL, logger="mj.scheduled_post_worker"):
        with pytest.raises(OperationalError):
            with SessionLocal() as db:
                worker.process_claimed_post(db, pid_both_fail, worker_id="db-w1", now=now)

    assert any("fb_orphan_999" in rec.message for rec in caplog.records)
    monkeypatch.setattr(worker, "_finalize_post", original_finalize)
    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_both_fail).status == "publishing"

    # After lease expires, stale recovery moves it to needs_review — never re-published
    later = worker.run_worker_cycle(SessionLocal, worker_id="db-w2", lease_seconds=300, now=now + timedelta(minutes=6))
    assert later["recovered"] == 1
    assert later["claimed"] == 0
    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_both_fail).status == "needs_review"


def test_repeated_polling_never_reclaims_published_or_terminal_posts(worker_env, monkeypatch):
    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=1),
        content="Only once",
    )
    calls = 0

    def fake_publish(fb_page_id, *_a, **_kw):
        nonlocal calls
        calls += 1
        return {"meta_post_id": f"{fb_page_id}_only_once", "raw_id": "only_once"}

    monkeypatch.setattr(worker, "publish_facebook_page_post", fake_publish)

    for step in range(5):
        stats = worker.run_worker_cycle(
            SessionLocal,
            worker_id=f"poll-worker-{step}",
            now=now + timedelta(minutes=step),
        )
        if step == 0:
            assert stats["published"] == 1
        else:
            assert stats["claimed"] == 0
            assert stats["published"] == 0

    assert calls == 1
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid)
        assert p.status == "published"
        assert p.attempt_count == 1


def test_manual_publish_blocks_active_lock_and_needs_review(worker_env, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.v1.scheduled_posts import require_post_editor, router as sp_router
    from app.core.permissions import WorkspaceRoleContext, default_permissions_for_role
    from app.core.security import get_current_user
    from app.database.session import get_db

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid_publishing = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=1),
        content="Worker currently publishing",
        status="publishing",
        locked_at=now,
        locked_by="active-worker",
    )
    pid_review = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=2),
        content="Needs review",
        status="needs_review",
    )
    pid_timeout = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=3),
        content="Manual timeout",
        status="scheduled",
    )

    app = FastAPI()
    app.include_router(sp_router, prefix="/api/v1")

    def override_get_db():
        with SessionLocal() as db:
            yield db

    def override_user():
        with SessionLocal() as db:
            return db.get(User, ctx["user_id"])

    def override_role():
        return WorkspaceRoleContext(
            user_id=ctx["user_id"],
            workspace_id=ctx["workspace_id"],
            role="OWNER",
            permissions=default_permissions_for_role("OWNER"),
            is_owner=True,
            is_implicit_owner=True,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[require_post_editor] = override_role

    client = TestClient(app)

    # Cannot manually publish or edit an actively publishing post
    assert client.post(f"/api/v1/scheduled-posts/{pid_publishing}/publish").status_code == 409
    assert (
        client.patch(
            f"/api/v1/scheduled-posts/{pid_publishing}",
            json={"status": "scheduled"},
        ).status_code
        == 409
    )

    # Cannot manually retry a needs_review post without clearing review
    assert client.post(f"/api/v1/scheduled-posts/{pid_review}/publish").status_code == 409

    # Cannot manually set status to 'publishing' via PATCH
    assert (
        client.patch(
            f"/api/v1/scheduled-posts/{pid_timeout}",
            json={"status": "publishing"},
        ).status_code
        == 400
    )

    # Manual publish hitting ambiguous_timeout moves post to needs_review (not failed)
    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.publish_facebook_page_post",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            MetaGraphError("Timed out after dispatch", category="ambiguous_timeout")
        ),
    )
    r_timeout = client.post(f"/api/v1/scheduled-posts/{pid_timeout}/publish")
    assert r_timeout.status_code == 502
    with SessionLocal() as db:
        p = db.get(ScheduledPost, pid_timeout)
        assert p.status == "needs_review"
        assert p.locked_at is None
        assert p.locked_by is None

    # Subsequent manual publish is blocked by needs_review
    assert client.post(f"/api/v1/scheduled-posts/{pid_timeout}/publish").status_code == 409


def test_meta_error_classification_for_publish_writes():
    from app.integrations.meta_graph import _classify_meta_error

    # Codeless 500/502/503/504 on POST publish writes MUST be ambiguous_timeout (needs_review)
    for code in (500, 502, 503, 504):
        cat, is_auth = _classify_meta_error(code, None, None, is_publish_write=True)
        assert cat == "ambiguous_timeout"
        assert is_auth is False

    # Meta codes 1 and 2 on POST publish writes MUST be ambiguous_timeout (needs_review)
    for err_code in (1, 2):
        assert _classify_meta_error(500, err_code, None, is_publish_write=True) == ("ambiguous_timeout", False)
        assert _classify_meta_error(400, err_code, None, is_publish_write=True) == ("ambiguous_timeout", False)

    # Non-publish calls keep existing temporary_error behavior for backwards compatibility
    for code in (502, 503, 504):
        cat, _ = _classify_meta_error(code, None, None, is_publish_write=False)
        assert cat == "temporary_error"
    for err_code in (1, 2):
        assert _classify_meta_error(500, err_code, None, is_publish_write=False) == ("temporary_error", False)

    # HTTP 429 and explicit Meta rate-limit codes remain safely retryable
    assert _classify_meta_error(429, None, None, is_publish_write=True) == ("temporary_error", False)
    for rl_code in (4, 17, 32, 341, 613):
        assert _classify_meta_error(400, rl_code, None, is_publish_write=True) == ("temporary_error", False)

    # Auth/permission/invalid errors remain distinct
    assert _classify_meta_error(400, 190, None, is_publish_write=True) == ("needs_reauth", True)
    assert _classify_meta_error(400, 200, None, is_publish_write=True) == ("permission_missing", False)
    assert _classify_meta_error(400, 100, None, is_publish_write=True) == ("invalid_request", False)


def test_codeless_502_503_504_move_worker_post_to_needs_review(worker_env, monkeypatch):
    import httpx
    from app.integrations import meta_graph

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pids = [
        worker_env["create_post"](
            workspace_id=ctx["workspace_id"],
            page_id=ctx["page_id"],
            user_id=ctx["user_id"],
            scheduled_for=now - timedelta(seconds=10),
            content=f"status-{st}",
        )
        for st in (502, 503, 504, 429)
    ]

    class FakeResp:
        def __init__(self, status_code):
            self.status_code = status_code

        def json(self):
            return {}

    class FakeClient:
        def post(self, _url, data=None):
            status_code = int((data or {})["message"].split("-")[1])
            return FakeResp(status_code)

    monkeypatch.setattr(meta_graph, "_get_shared_http_client", lambda: FakeClient())
    monkeypatch.setattr(httpx, "Response", httpx.Response)

    stats = worker.run_worker_cycle(SessionLocal, worker_id="gw-worker", max_attempts=3, now=now)
    assert stats["needs_review"] == 3
    assert stats["retried"] == 1

    with SessionLocal() as db:
        for pid in pids[:3]:
            assert db.get(ScheduledPost, pid).status == "needs_review"
        assert db.get(ScheduledPost, pids[3]).status == "scheduled"


def test_partial_unique_indexes_prevent_duplicate_meta_id_and_idem_key(worker_env):
    from sqlalchemy.exc import IntegrityError

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    # Multiple NULL meta_post_id / idempotency_key rows are allowed
    with SessionLocal() as db:
        db.add_all([
            ScheduledPost(
                workspace_id=ctx["workspace_id"],
                facebook_page_id=ctx["page_id"],
                created_by_user_id=ctx["user_id"],
                content="Null A",
                scheduled_for=now,
                status="draft",
            ),
            ScheduledPost(
                workspace_id=ctx["workspace_id"],
                facebook_page_id=ctx["page_id"],
                created_by_user_id=ctx["user_id"],
                content="Null B",
                scheduled_for=now,
                status="draft",
            ),
        ])
        db.commit()

    # Duplicate non-NULL meta_post_id is rejected at DB level
    with SessionLocal() as db:
        db.add(
            ScheduledPost(
                workspace_id=ctx["workspace_id"],
                facebook_page_id=ctx["page_id"],
                created_by_user_id=ctx["user_id"],
                content="First meta",
                scheduled_for=now,
                status="published",
                meta_post_id="unique_fb_101",
            )
        )
        db.commit()
    with SessionLocal() as db:
        db.add(
            ScheduledPost(
                workspace_id=ctx["workspace_id"],
                facebook_page_id=ctx["page_id"],
                created_by_user_id=ctx["user_id"],
                content="Duplicate meta",
                scheduled_for=now,
                status="published",
                meta_post_id="unique_fb_101",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    # Duplicate (workspace_id, idempotency_key) is rejected at DB level
    with SessionLocal() as db:
        db.add(
            ScheduledPost(
                workspace_id=ctx["workspace_id"],
                facebook_page_id=ctx["page_id"],
                created_by_user_id=ctx["user_id"],
                content="First idem",
                scheduled_for=now,
                status="publishing",
                idempotency_key="idem-abc",
            )
        )
        db.commit()
    with SessionLocal() as db:
        db.add(
            ScheduledPost(
                workspace_id=ctx["workspace_id"],
                facebook_page_id=ctx["page_id"],
                created_by_user_id=ctx["user_id"],
                content="Duplicate idem",
                scheduled_for=now,
                status="publishing",
                idempotency_key="idem-abc",
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_publish_now_and_media_idempotency_and_needs_review_resolution(worker_env, monkeypatch):
    import base64
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.v1.scheduled_posts import require_post_editor, router as sp_router
    from app.core.permissions import WorkspaceRoleContext, default_permissions_for_role
    from app.core.security import get_current_user
    from app.database.session import get_db

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    app = FastAPI()
    app.include_router(sp_router, prefix="/api/v1")

    def override_get_db():
        with SessionLocal() as db:
            yield db

    def override_user():
        with SessionLocal() as db:
            return db.get(User, ctx["user_id"])

    def override_role():
        return WorkspaceRoleContext(
            user_id=ctx["user_id"],
            workspace_id=ctx["workspace_id"],
            role="OWNER",
            permissions=default_permissions_for_role("OWNER"),
            is_owner=True,
            is_implicit_owner=True,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[require_post_editor] = override_role
    client = TestClient(app)

    pub_calls = []

    def fake_pub(_page_id, _tok, *, message, link=None, image_url=None):
        pub_calls.append(message)
        return {"meta_post_id": f"fb_idem_{len(pub_calls)}", "raw_id": str(len(pub_calls))}

    monkeypatch.setattr("app.api.v1.scheduled_posts.publish_facebook_page_post", fake_pub)

    # Same idempotency key twice -> only 1 Meta call, second is idempotent_replay
    r1 = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={
            "facebook_page_id": str(ctx["page_id"]),
            "content": "Double click post",
            "idempotency_key": "key-double-1",
        },
    )
    r2 = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={
            "facebook_page_id": str(ctx["page_id"]),
            "content": "Double click post",
            "idempotency_key": "key-double-1",
        },
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]
    assert r2.json()["idempotent_replay"] is True
    assert len(pub_calls) == 1

    # Different key -> separate intentional post succeeds
    r3 = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={
            "facebook_page_id": str(ctx["page_id"]),
            "content": "Second intentional post",
        },
        headers={"Idempotency-Key": "key-separate-2"},
    )
    assert r3.status_code == 201
    assert r3.json()["id"] != r1.json()["id"]
    assert len(pub_calls) == 2

    # Media publish idempotency via header
    media_calls = 0

    def fake_media(*_a, **_kw):
        nonlocal media_calls
        media_calls += 1
        return {"meta_post_id": f"fb_media_{media_calls}", "media_url": "https://cdn.fb.test/pic.png"}

    monkeypatch.setattr("app.api.v1.scheduled_posts.publish_facebook_page_media_upload", fake_media)
    img_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode("ascii")
    m1 = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": str(ctx["page_id"]),
            "content": "Media post",
            "filename": "test.png",
            "content_type": "image/png",
            "media_base64": img_b64,
        },
        headers={"Idempotency-Key": "media-key-1"},
    )
    m2 = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": str(ctx["page_id"]),
            "content": "Media post",
            "filename": "test.png",
            "content_type": "image/png",
            "media_base64": img_b64,
        },
        headers={"Idempotency-Key": "media-key-1"},
    )
    assert m1.status_code == 201
    assert m2.status_code == 201
    assert m2.json()["idempotent_replay"] is True
    assert media_calls == 1

    # Ambiguous publish-now timeout moves to needs_review and blocks replay
    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.publish_facebook_page_post",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            MetaGraphError("Proxy 504", http_status=504, category="ambiguous_timeout")
        ),
    )
    rt = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={
            "facebook_page_id": str(ctx["page_id"]),
            "content": "Ambiguous 504",
            "idempotency_key": "key-ambig-504",
        },
    )
    assert rt.status_code == 502
    assert (
        client.post(
            "/api/v1/scheduled-posts/publish-now",
            json={
                "facebook_page_id": str(ctx["page_id"]),
                "content": "Ambiguous 504",
                "idempotency_key": "key-ambig-504",
            },
        ).status_code
        == 409
    )

    with SessionLocal() as db:
        ambig_post = db.scalar(
            select(ScheduledPost).where(ScheduledPost.idempotency_key == "key-ambig-504")
        )
        assert ambig_post is not None
        assert ambig_post.status == "needs_review"
        ambig_id = str(ambig_post.id)

    # PATCH cannot move needs_review directly to scheduled or draft
    assert (
        client.patch(f"/api/v1/scheduled-posts/{ambig_id}", json={"status": "scheduled"}).status_code
        == 409
    )
    assert (
        client.patch(f"/api/v1/scheduled-posts/{ambig_id}", json={"status": "draft"}).status_code
        == 409
    )

    # resolve-review requires confirm_checked_facebook=True
    assert (
        client.post(
            f"/api/v1/scheduled-posts/{ambig_id}/resolve-review",
            json={"resolution": "mark_published", "confirm_checked_facebook": False},
        ).status_code
        == 400
    )

    # Explicit confirmation resolves cleanly to published with meta_post_id
    r_res = client.post(
        f"/api/v1/scheduled-posts/{ambig_id}/resolve-review",
        json={
            "resolution": "mark_published",
            "confirm_checked_facebook": True,
            "meta_post_id": "fb_checked_live_42",
            "note": "Verified live on Page.",
        },
    )
    assert r_res.status_code == 200
    assert r_res.json()["status"] == "published"
    assert r_res.json()["meta_post_id"] == "fb_checked_live_42"

    # allow_retry works only when meta_post_id is NULL and confirmation is true
    pid_retry_review = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(minutes=2),
        content="Not on FB after check",
        status="needs_review",
    )
    r_allow = client.post(
        f"/api/v1/scheduled-posts/{pid_retry_review}/resolve-review",
        json={"resolution": "allow_retry", "confirm_checked_facebook": True, "note": "Confirmed absent"},
    )
    assert r_allow.status_code == 200
    assert r_allow.json()["status"] == "scheduled"


def test_meta_codes_1_and_2_never_auto_retry_on_publish(worker_env, monkeypatch):
    from app.integrations import meta_graph

    SessionLocal = worker_env["SessionLocal"]
    ctx = worker_env["create_ws_page"]()
    now = datetime.now(timezone.utc)

    pid_code_1 = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=20),
        content="err-code-1",
    )
    pid_code_2 = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=15),
        content="err-code-2",
    )
    pid_rate_limit = worker_env["create_post"](
        workspace_id=ctx["workspace_id"],
        page_id=ctx["page_id"],
        user_id=ctx["user_id"],
        scheduled_for=now - timedelta(seconds=10),
        content="err-code-4",
    )

    dispatch_counts = {"err-code-1": 0, "err-code-2": 0, "err-code-4": 0}

    class FakeResp:
        def __init__(self, status_code, code):
            self.status_code = status_code
            self._code = code

        def json(self):
            return {"error": {"code": self._code, "message": f"Meta error {self._code}"}}

    class FakeClient:
        def post(self, _url, data=None):
            msg = (data or {}).get("message", "")
            dispatch_counts[msg] += 1
            code = int(msg.split("-")[-1])
            return FakeResp(500 if code in (1, 2) else 400, code)

    monkeypatch.setattr(meta_graph, "_get_shared_http_client", lambda: FakeClient())

    # First cycle: codes 1 & 2 move straight to needs_review; rate-limit code 4 retries
    s1 = worker.run_worker_cycle(SessionLocal, worker_id="code12-w1", max_attempts=3, now=now)
    assert s1["needs_review"] == 2
    assert s1["retried"] == 1
    assert dispatch_counts == {"err-code-1": 1, "err-code-2": 1, "err-code-4": 1}

    # Subsequent cycle past backoff: codes 1 & 2 are NOT claimed or republished; only code 4 retries
    s2 = worker.run_worker_cycle(
        SessionLocal,
        worker_id="code12-w2",
        max_attempts=3,
        now=now + timedelta(minutes=5),
    )
    assert s2["claimed"] == 1
    assert s2["retried"] == 1
    assert s2["needs_review"] == 0
    assert dispatch_counts == {"err-code-1": 1, "err-code-2": 1, "err-code-4": 2}

    with SessionLocal() as db:
        assert db.get(ScheduledPost, pid_code_1).status == "needs_review"
        assert db.get(ScheduledPost, pid_code_2).status == "needs_review"
        assert db.get(ScheduledPost, pid_rate_limit).status == "scheduled"
        assert db.get(ScheduledPost, pid_code_1).attempt_count == 1
        assert db.get(ScheduledPost, pid_code_2).attempt_count == 1
        assert db.get(ScheduledPost, pid_rate_limit).attempt_count == 2

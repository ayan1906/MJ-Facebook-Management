import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import threading
import uuid
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import scheduled_posts as sp_api
from app.core.encryption import encrypt_token
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.integrations.meta_graph import MetaGraphError
from app.models import (
    FacebookPage,
    ScheduledPost,
    SubscriptionPlan,
    UsageRecord,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults
from app.services.usage_service import enforce_usage_limit

DHAKA_TZ = ZoneInfo("Asia/Dhaka")


@pytest.fixture()
def draft_env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        seed_billing_defaults(db)
        plan_pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        plan_quota = SubscriptionPlan(
            name="Tiny Quota",
            slug="tiny-quota",
            monthly_price=0,
            currency="BDT",
            is_active=True,
            is_public=False,
            sort_order=99,
            limits={**plan_pro.limits, "scheduled_posts_per_month": 2},
            features={**plan_pro.features, "unlimited_scheduled_posts": False},
        )
        db.add(plan_quota)
        db.flush()

        ws_a = Workspace(name="Workspace A", slug="ws-a", status="active")
        ws_b = Workspace(name="Workspace B", slug="ws-b", status="active")
        ws_quota = Workspace(name="Quota WS", slug="ws-q", status="active")
        db.add_all([ws_a, ws_b, ws_quota])
        db.flush()

        now = datetime.now(timezone.utc)
        db.add_all([
            WorkspaceSubscription(workspace_id=ws_a.id, plan_id=plan_pro.id, status="active", billing_cycle="monthly", starts_at=now - timedelta(days=1), expires_at=now + timedelta(days=29)),
            WorkspaceSubscription(workspace_id=ws_b.id, plan_id=plan_pro.id, status="active", billing_cycle="monthly", starts_at=now - timedelta(days=1), expires_at=now + timedelta(days=29)),
            WorkspaceSubscription(workspace_id=ws_quota.id, plan_id=plan_quota.id, status="active", billing_cycle="monthly", starts_at=now - timedelta(days=1), expires_at=now + timedelta(days=29)),
        ])

        def make_user(ws_id, email, name, role):
            u = User(
                workspace_id=ws_id,
                supabase_user_id=uuid.uuid4(),
                email=email,
                full_name=name,
                role="customer_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            db.flush()
            db.add(WorkspaceMembership(workspace_id=ws_id, user_id=u.id, role=role, status="active"))
            return u

        owner_a = make_user(ws_a.id, "owner-a@test.local", "Owner A", "OWNER")
        admin_a = make_user(ws_a.id, "admin-a@test.local", "Admin A", "ADMIN")
        mod_a = make_user(ws_a.id, "mod-a@test.local", "Mod A", "MODERATOR")
        viewer_a = make_user(ws_a.id, "viewer-a@test.local", "Viewer A", "VIEWER")
        owner_b = make_user(ws_b.id, "owner-b@test.local", "Owner B", "OWNER")
        owner_q = make_user(ws_quota.id, "owner-q@test.local", "Quota Owner", "OWNER")

        page_a1 = FacebookPage(
            workspace_id=ws_a.id,
            fb_page_id="fb_page_a1",
            name="MJ Store A1",
            encrypted_page_access_token=encrypt_token("FAKE_TOKEN_NEVER_EXPOSE"),
            is_connected=True,
            connection_status="connected",
            token_is_valid=True,
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
        )
        page_a2 = FacebookPage(
            workspace_id=ws_a.id,
            fb_page_id="fb_page_a2",
            name="MJ Store A2",
            encrypted_page_access_token=encrypt_token("FAKE_TOKEN_A2"),
            is_connected=True,
            connection_status="connected",
            token_is_valid=True,
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
        )
        page_b = FacebookPage(
            workspace_id=ws_b.id,
            fb_page_id="fb_page_b1",
            name="Other Brand B",
            encrypted_page_access_token=encrypt_token("FAKE_TOKEN_B"),
            is_connected=True,
            connection_status="connected",
            token_is_valid=True,
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
        )
        db.add_all([page_a1, page_a2, page_b])
        db.commit()

        ids = {
            "ws_a": ws_a.id,
            "ws_b": ws_b.id,
            "ws_quota": ws_quota.id,
            "owner_a": owner_a.id,
            "admin_a": admin_a.id,
            "mod_a": mod_a.id,
            "viewer_a": viewer_a.id,
            "owner_b": owner_b.id,
            "owner_q": owner_q.id,
            "page_a1": str(page_a1.id),
            "page_a2": str(page_a2.id),
            "page_b": str(page_b.id),
        }

    app = FastAPI()
    app.include_router(sp_api.router, prefix="/api/v1")
    active = {"user_id": ids["owner_a"]}

    def override_db():
        with SessionLocal() as db:
            yield db

    def override_user():
        with SessionLocal() as db:
            return db.get(User, active["user_id"])

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user

    try:
        yield {"client": TestClient(app), "active": active, "ids": ids, "SessionLocal": SessionLocal}
    finally:
        engine.dispose()


def test_draft_crud_filters_sorting_pagination_and_duplicate(draft_env):
    client = draft_env["client"]
    ids = draft_env["ids"]

    # Create text draft without scheduled_for (defaults cleanly to future)
    r_text = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Flash Sale",
            "content": "Big weekend offer starts soon!",
            "facebook_page_id": ids["page_a1"],
            "status": "draft",
        },
    )
    assert r_text.status_code == 201
    text_draft = r_text.json()
    assert text_draft["status"] == "draft"
    assert text_draft["post_type"] == "text"
    assert text_draft["created_by_name"] == "Owner A"
    assert "FAKE_TOKEN" not in json.dumps(text_draft)

    # Create image draft on page A2
    r_img = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Banner Post",
            "content": "New collection arrived",
            "media_url": "https://cdn.example.com/banner.jpg",
            "facebook_page_id": ids["page_a2"],
            "status": "draft",
        },
    )
    assert r_img.status_code == 201
    img_draft = r_img.json()
    assert img_draft["post_type"] == "image"

    # Create link draft on page A1
    r_link = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Blog Link",
            "content": "Read our latest guide",
            "media_url": "https://mjbrand.example.com/guide",
            "facebook_page_id": ids["page_a1"],
            "status": "draft",
        },
    )
    assert r_link.status_code == 201
    assert r_link.json()["post_type"] == "link"

    # Pagination
    r_p1 = client.get("/api/v1/scheduled-posts?status=draft&page=1&page_size=2&sort=newest")
    assert r_p1.status_code == 200
    assert r_p1.json()["total"] == 3
    assert len(r_p1.json()["items"]) == 2
    assert r_p1.json()["items"][0]["title"] == "Blog Link"

    r_old = client.get("/api/v1/scheduled-posts?status=draft&sort=oldest")
    assert r_old.status_code == 200
    assert r_old.json()["items"][0]["title"] == "Flash Sale"

    # Page filter & content search
    r_page = client.get(f"/api/v1/scheduled-posts?status=draft&facebook_page_id={ids['page_a2']}")
    assert r_page.json()["total"] == 1
    assert r_page.json()["items"][0]["id"] == img_draft["id"]

    r_search = client.get("/api/v1/scheduled-posts?status=draft&search=weekend")
    assert r_search.json()["total"] == 1
    assert r_search.json()["items"][0]["id"] == text_draft["id"]

    # Date filter (today in Asia/Dhaka includes, far future excludes)
    today_dhaka = datetime.now(DHAKA_TZ).strftime("%Y-%m-%d")
    assert client.get(f"/api/v1/scheduled-posts?status=draft&date_from={today_dhaka}&date_to={today_dhaka}").json()["total"] == 3
    assert client.get("/api/v1/scheduled-posts?status=draft&date_from=2099-01-01").json()["total"] == 0
    assert client.get("/api/v1/scheduled-posts?status=draft&date_from=not-a-date").status_code == 400
    assert client.get("/api/v1/scheduled-posts?status=draft&sort=random").status_code == 400

    # Get individual draft
    r_get = client.get(f"/api/v1/scheduled-posts/{img_draft['id']}")
    assert r_get.status_code == 200
    assert r_get.json()["post_type"] == "image"

    # Update draft
    r_upd = client.patch(
        f"/api/v1/scheduled-posts/{text_draft['id']}",
        json={"title": "Flash Sale Updated", "content": "Updated weekend offer!"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["title"] == "Flash Sale Updated"
    assert r_upd.json()["status"] == "draft"

    # Duplicate draft
    r_dup = client.post(f"/api/v1/scheduled-posts/{img_draft['id']}/duplicate")
    assert r_dup.status_code == 201
    dup = r_dup.json()
    assert dup["id"] != img_draft["id"]
    assert dup["title"] == "Banner Post (Copy)"
    assert dup["status"] == "draft"
    assert dup["media_url"] == "https://cdn.example.com/banner.jpg"
    assert dup["meta_post_id"] is None

    # Delete duplicate
    r_del = client.delete(f"/api/v1/scheduled-posts/{dup['id']}")
    assert r_del.status_code == 200
    assert client.get(f"/api/v1/scheduled-posts/{dup['id']}").status_code == 404


def test_draft_publish_schedule_and_duplicate_publish_protection(draft_env, monkeypatch):
    client = draft_env["client"]
    ids = draft_env["ids"]
    SessionLocal = draft_env["SessionLocal"]

    published_calls = []

    def fake_publish(fb_page_id, token, *, message="", link=None, image_url=None):
        published_calls.append((fb_page_id, message, link, image_url))
        return {"meta_post_id": f"{fb_page_id}_{100 + len(published_calls)}"}

    monkeypatch.setattr(sp_api, "publish_facebook_page_post", fake_publish)

    # Draft without page cannot be scheduled directly
    r_nopage = client.post("/api/v1/scheduled-posts", json={"content": "No page yet", "status": "draft"})
    assert r_nopage.status_code == 201
    nopage_id = r_nopage.json()["id"]
    r_sched_fail = client.patch(f"/api/v1/scheduled-posts/{nopage_id}", json={"status": "scheduled"})
    assert r_sched_fail.status_code == 400

    # Assign page + future schedule succeeds
    future_iso = (datetime.now(DHAKA_TZ) + timedelta(hours=4)).isoformat()
    r_sched_ok = client.patch(
        f"/api/v1/scheduled-posts/{nopage_id}",
        json={"status": "scheduled", "facebook_page_id": ids["page_a1"], "scheduled_for": future_iso},
    )
    assert r_sched_ok.status_code == 200
    assert r_sched_ok.json()["status"] == "scheduled"

    # Past scheduled_for stored in DB cannot be promoted from draft to scheduled without updating time
    with SessionLocal() as db:
        stale_draft = ScheduledPost(
            workspace_id=ids["ws_a"],
            facebook_page_id=uuid.UUID(ids["page_a1"]),
            created_by_user_id=ids["owner_a"],
            title="Old Draft",
            content="Old content",
            scheduled_for=datetime.now(timezone.utc) - timedelta(hours=2),
            status="draft",
        )
        db.add(stale_draft)
        db.commit()
        stale_id = str(stale_draft.id)
    assert client.patch(f"/api/v1/scheduled-posts/{stale_id}", json={"status": "scheduled"}).status_code == 400

    # Publish draft immediately + duplicate publish returns 409
    r_draft = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Publish Me",
            "content": "Live now!",
            "media_url": "https://cdn.example.com/photo.png",
            "facebook_page_id": ids["page_a1"],
            "status": "draft",
        },
    )
    pub_id = r_draft.json()["id"]
    r_pub = client.post(f"/api/v1/scheduled-posts/{pub_id}/publish")
    assert r_pub.status_code == 200
    assert r_pub.json()["status"] == "published"
    assert r_pub.json()["meta_post_id"] == "fb_page_a1_101"
    assert published_calls == [("fb_page_a1", "Live now!", None, "https://cdn.example.com/photo.png")]

    r_pub_again = client.post(f"/api/v1/scheduled-posts/{pub_id}/publish")
    assert r_pub_again.status_code == 409
    assert len(published_calls) == 1


def test_draft_rbac_isolation_invalid_inputs_and_quota(draft_env):
    client = draft_env["client"]
    active = draft_env["active"]
    ids = draft_env["ids"]

    # Invalid media URLs rejected
    for bad_url in ("javascript:alert(1)", "ftp://example.com/a.jpg", "https://", "not-a-url"):
        r_bad = client.post(
            "/api/v1/scheduled-posts",
            json={"content": "Bad media", "media_url": bad_url, "status": "draft"},
        )
        assert r_bad.status_code == 400

    # Cross-workspace page ID rejected (403)
    assert (
        client.post(
            "/api/v1/scheduled-posts",
            json={"content": "Hijack", "facebook_page_id": ids["page_b"], "status": "draft"},
        ).status_code
        == 403
    )

    # Create draft as OWNER, verify ADMIN & MODERATOR can edit/duplicate, VIEWER gets 403 on all mutations
    draft_id = client.post(
        "/api/v1/scheduled-posts",
        json={"title": "RBAC Draft", "content": "Shared draft", "facebook_page_id": ids["page_a1"], "status": "draft"},
    ).json()["id"]

    active["user_id"] = ids["admin_a"]
    assert client.patch(f"/api/v1/scheduled-posts/{draft_id}", json={"title": "Admin Edit"}).status_code == 200

    active["user_id"] = ids["mod_a"]
    r_mod_dup = client.post(f"/api/v1/scheduled-posts/{draft_id}/duplicate")
    assert r_mod_dup.status_code == 201
    mod_dup_id = r_mod_dup.json()["id"]

    active["user_id"] = ids["viewer_a"]
    assert client.get("/api/v1/scheduled-posts?status=draft").status_code == 200
    assert client.get(f"/api/v1/scheduled-posts/{draft_id}").status_code == 200
    assert client.post("/api/v1/scheduled-posts", json={"content": "No", "status": "draft"}).status_code == 403
    assert client.patch(f"/api/v1/scheduled-posts/{draft_id}", json={"title": "No"}).status_code == 403
    assert client.post(f"/api/v1/scheduled-posts/{draft_id}/duplicate").status_code == 403
    assert client.post(f"/api/v1/scheduled-posts/{draft_id}/publish").status_code == 403
    assert client.delete(f"/api/v1/scheduled-posts/{draft_id}").status_code == 403

    # Cross-workspace isolation (WS B cannot see or touch WS A drafts)
    active["user_id"] = ids["owner_b"]
    assert client.get("/api/v1/scheduled-posts?status=draft").json()["total"] == 0
    assert client.get(f"/api/v1/scheduled-posts/{draft_id}").status_code == 404
    assert client.patch(f"/api/v1/scheduled-posts/{draft_id}", json={"title": "Steal"}).status_code == 404
    assert client.post(f"/api/v1/scheduled-posts/{draft_id}/duplicate").status_code == 404
    assert client.post(f"/api/v1/scheduled-posts/{draft_id}/publish").status_code == 404
    assert client.delete(f"/api/v1/scheduled-posts/{mod_dup_id}").status_code == 404

    # Subscription quota enforcement (Free plan limit = 2)
    active["user_id"] = ids["owner_q"]
    q1 = client.post("/api/v1/scheduled-posts", json={"content": "Draft 1", "status": "draft"})
    assert q1.status_code == 201
    q2 = client.post(f"/api/v1/scheduled-posts/{q1.json()['id']}/duplicate")
    assert q2.status_code == 201
    q3_create = client.post("/api/v1/scheduled-posts", json={"content": "Draft 3", "status": "draft"})
    assert q3_create.status_code == 429
    assert q3_create.json()["detail"]["error"] == "MONTHLY_POST_LIMIT_REACHED"
    q3_dup = client.post(f"/api/v1/scheduled-posts/{q1.json()['id']}/duplicate")
    assert q3_dup.status_code == 429
    assert q3_dup.json()["detail"]["error"] == "MONTHLY_POST_LIMIT_REACHED"


def test_quota_expiry_commit_false_preserves_transaction_lock(draft_env):
    SessionLocal = draft_env["SessionLocal"]
    ids = draft_env["ids"]

    with SessionLocal() as db:
        # Expire ws_a's Pro subscription (due in the past)
        sub = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ids["ws_a"]))
        sub.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    commits = []
    with SessionLocal() as db:
        def _count_commit(_session):
            commits.append(1)

        event.listen(db, "after_commit", _count_commit)
        try:
            # Must flush expiry WITHOUT committing early and releasing FOR UPDATE lock
            res = enforce_usage_limit(
                db,
                ids["ws_a"],
                "scheduled_posts",
                increment=1,
                commit_expiry=False,
            )
            assert res is not None
            assert res.plan_slug == "free"
            assert commits == []
            sub_after = db.scalar(
                select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == ids["ws_a"])
            )
            assert sub_after.status == "expired"
            db.commit()
            assert len(commits) == 1
        finally:
            event.remove(db, "after_commit", _count_commit)


def test_duplicate_idempotency_repeated_header_body_and_isolation(draft_env):
    client = draft_env["client"]
    active = draft_env["active"]
    ids = draft_env["ids"]
    SessionLocal = draft_env["SessionLocal"]

    src_a = client.post(
        "/api/v1/scheduled-posts",
        json={"title": "Original A", "content": "A copy source", "facebook_page_id": ids["page_a1"], "status": "draft"},
    ).json()["id"]

    # Repeated JSON body idempotency key returns same copy & consumes quota once
    r1 = client.post(f"/api/v1/scheduled-posts/{src_a}/duplicate", json={"idempotency_key": "dup-key-1"})
    assert r1.status_code == 201
    r2 = client.post(f"/api/v1/scheduled-posts/{src_a}/duplicate", json={"idempotency_key": "dup-key-1"})
    assert r2.status_code == 201
    assert r2.json()["id"] == r1.json()["id"]
    assert r2.json()["idempotent_replay"] is True

    # Repeated Idempotency-Key header also replays
    r3 = client.post(f"/api/v1/scheduled-posts/{src_a}/duplicate", headers={"Idempotency-Key": "dup-key-1"})
    assert r3.status_code == 201
    assert r3.json()["id"] == r1.json()["id"]
    assert r3.json()["idempotent_replay"] is True

    with SessionLocal() as db:
        draft_count = len(db.scalars(select(ScheduledPost).where(ScheduledPost.workspace_id == ids["ws_a"])).all())
        assert draft_count == 2  # Original + 1 copy only
        used = sum(
            r.quantity
            for r in db.scalars(
                select(UsageRecord).where(
                    UsageRecord.workspace_id == ids["ws_a"],
                    UsageRecord.metric == "scheduled_posts",
                )
            ).all()
        )
        assert used == 2

    # Separate workspace can safely reuse the same key string without leaking WS A's draft
    active["user_id"] = ids["owner_b"]
    src_b = client.post(
        "/api/v1/scheduled-posts",
        json={"title": "Original B", "content": "B copy source", "facebook_page_id": ids["page_b"], "status": "draft"},
    ).json()["id"]
    rb = client.post(f"/api/v1/scheduled-posts/{src_b}/duplicate", json={"idempotency_key": "dup-key-1"})
    assert rb.status_code == 201
    assert rb.json()["id"] != r1.json()["id"]
    assert rb.json()["workspace_id"] == str(ids["ws_b"])


def test_concurrent_duplicate_idempotency_and_quota(tmp_path):
    db_file = tmp_path / "draft_conc.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        seed_billing_defaults(db)
        plan_pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        plan_q = SubscriptionPlan(
            name="Tiny",
            slug="tiny-conc",
            monthly_price=0,
            currency="BDT",
            is_active=True,
            is_public=False,
            sort_order=99,
            limits={**plan_pro.limits, "scheduled_posts_per_month": 2},
            features={**plan_pro.features, "unlimited_scheduled_posts": False},
        )
        db.add(plan_q)
        db.flush()
        ws = Workspace(name="Conc WS", slug="conc-ws", status="active")
        db.add(ws)
        db.flush()
        now = datetime.now(timezone.utc)
        db.add(
            WorkspaceSubscription(
                workspace_id=ws.id,
                plan_id=plan_q.id,
                status="active",
                billing_cycle="monthly",
                starts_at=now - timedelta(days=1),
                expires_at=now + timedelta(days=29),
            )
        )
        owner = User(
            workspace_id=ws.id,
            supabase_user_id=uuid.uuid4(),
            email="conc@test.local",
            full_name="Conc Owner",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        db.add(owner)
        db.flush()
        db.add(WorkspaceMembership(workspace_id=ws.id, user_id=owner.id, role="OWNER", status="active"))
        db.commit()
        ws_id = ws.id
        owner_id = owner.id

    app = FastAPI()
    app.include_router(sp_api.router, prefix="/api/v1")
    serialize_lock = threading.Lock()

    def override_db():
        with SessionLocal() as db:
            yield db

    def override_user():
        with SessionLocal() as db:
            return db.get(User, owner_id)

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user

    # 1. Create initial draft (usage = 1 / 2)
    base_client = TestClient(app)
    r_src = base_client.post("/api/v1/scheduled-posts", json={"title": "Src", "content": "Seed", "status": "draft"})
    assert r_src.status_code == 201
    src_id = r_src.json()["id"]

    # 2. Concurrent duplicate with SAME idempotency_key -> exactly 1 copy created (usage = 2 / 2)
    def run_dup(key):
        with serialize_lock:
            c = TestClient(app)
            return c.post(f"/api/v1/scheduled-posts/{src_id}/duplicate", json={"idempotency_key": key})

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(run_dup, "same-dup-key") for _ in range(3)]
        resps = [f.result() for f in futs]

    assert all(r.status_code == 201 for r in resps)
    dup_ids = {r.json()["id"] for r in resps}
    assert len(dup_ids) == 1

    # 3. Concurrent distinct creates after quota reached (2 / 2) -> all rejected with 429
    def run_create(idx):
        c = TestClient(app)
        return c.post("/api/v1/scheduled-posts", json={"content": f"Overflow {idx}", "status": "draft"})

    with ThreadPoolExecutor(max_workers=3) as pool:
        overflow = list(pool.map(run_create, range(3)))
    assert all(r.status_code == 429 for r in overflow)

    with SessionLocal() as db:
        total_rows = len(db.scalars(select(ScheduledPost).where(ScheduledPost.workspace_id == ws_id)).all())
        assert total_rows == 2
        used = sum(
            r.quantity
            for r in db.scalars(
                select(UsageRecord).where(
                    UsageRecord.workspace_id == ws_id,
                    UsageRecord.metric == "scheduled_posts",
                )
            ).all()
        )
        assert used == 2
    engine.dispose()


def test_promote_existing_draft_with_local_media_and_failure_safety(draft_env, monkeypatch):
    client = draft_env["client"]
    active = draft_env["active"]
    ids = draft_env["ids"]
    SessionLocal = draft_env["SessionLocal"]
    tiny_png_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfakeimg").decode()

    # Create a draft (consumes 1 quota slot)
    r_draft = client.post(
        "/api/v1/scheduled-posts",
        json={"title": "Original Draft", "content": "Initial copy", "facebook_page_id": ids["page_a1"], "status": "draft"},
    )
    assert r_draft.status_code == 201
    draft_id = r_draft.json()["id"]

    # 1. Definite Meta failure preserves original draft cleanly & clears idempotency_key for retry
    def fail_definite(*_a, **_kw):
        raise MetaGraphError("Temporary Meta rejection", category="provider_error")

    monkeypatch.setattr(sp_api, "publish_facebook_page_media_upload", fail_definite)
    r_fail = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "draft_id": draft_id,
            "facebook_page_id": ids["page_a1"],
            "title": "Should not overwrite",
            "content": "Attempted copy",
            "filename": "photo.png",
            "content_type": "image/png",
            "media_base64": tiny_png_b64,
            "idempotency_key": "media-retry-1",
        },
    )
    assert r_fail.status_code == 502
    with SessionLocal() as db:
        preserved = db.get(ScheduledPost, uuid.UUID(draft_id))
        assert preserved.status == "draft"
        assert preserved.title == "Original Draft"
        assert preserved.content == "Initial copy"
        assert preserved.idempotency_key is None
        assert preserved.locked_at is None

    # 2. Successful Publish Now promotes SAME draft row in-place with ZERO extra quota & NO orphan draft
    def ok_upload(*_a, **_kw):
        return {"meta_post_id": "fb_page_a1_media_1", "media_url": "https://www.facebook.com/fb_page_a1_media_1"}

    monkeypatch.setattr(sp_api, "publish_facebook_page_media_upload", ok_upload)
    r_ok = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "draft_id": draft_id,
            "facebook_page_id": ids["page_a1"],
            "title": "Updated With Photo",
            "content": "Now live with image!",
            "filename": "photo.png",
            "content_type": "image/png",
            "media_base64": tiny_png_b64,
            "idempotency_key": "media-retry-2",
        },
    )
    assert r_ok.status_code == 201
    assert r_ok.json()["id"] == draft_id
    assert r_ok.json()["status"] == "published"
    assert r_ok.json()["meta_post_id"] == "fb_page_a1_media_1"

    with SessionLocal() as db:
        ws_posts = db.scalars(select(ScheduledPost).where(ScheduledPost.workspace_id == ids["ws_a"])).all()
        assert len(ws_posts) == 1
        used = sum(
            r.quantity
            for r in db.scalars(
                select(UsageRecord).where(
                    UsageRecord.workspace_id == ids["ws_a"],
                    UsageRecord.metric == "scheduled_posts",
                )
            ).all()
        )
        assert used == 1  # Still 1, NOT 2!

    # 3. Schedule Post promotion with new local media updates second draft in-place; ambiguous timeout -> needs_review
    draft2_id = client.post(
        "/api/v1/scheduled-posts",
        json={"title": "Sched Draft", "content": "Schedule me", "facebook_page_id": ids["page_a1"], "status": "draft"},
    ).json()["id"]
    future_iso = (datetime.now(DHAKA_TZ) + timedelta(hours=3)).isoformat()

    def ok_sched(*_a, **_kw):
        return {"meta_post_id": "fb_page_a1_media_sched_2", "media_url": "https://www.facebook.com/fb_page_a1_media_sched_2"}

    monkeypatch.setattr(sp_api, "publish_facebook_page_media_upload", ok_sched)
    r_sched = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "draft_id": draft2_id,
            "facebook_page_id": ids["page_a1"],
            "title": "Sched With Media",
            "content": "Native scheduled!",
            "filename": "photo.png",
            "content_type": "image/png",
            "media_base64": tiny_png_b64,
            "scheduled_for": future_iso,
            "status": "scheduled",
        },
    )
    assert r_sched.status_code == 201
    assert r_sched.json()["id"] == draft2_id
    assert r_sched.json()["status"] == "scheduled"

    # 4. Ambiguous timeout moves draft to needs_review (never blindly retried); RBAC & cross-ws enforced
    draft3_id = client.post(
        "/api/v1/scheduled-posts",
        json={"title": "Ambiguous Draft", "content": "Timeout test", "facebook_page_id": ids["page_a1"], "status": "draft"},
    ).json()["id"]

    active["user_id"] = ids["viewer_a"]
    assert client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "draft_id": draft3_id,
            "facebook_page_id": ids["page_a1"],
            "content": "No",
            "filename": "photo.png",
            "content_type": "image/png",
            "media_base64": tiny_png_b64,
        },
    ).status_code == 403

    active["user_id"] = ids["owner_b"]
    assert client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "draft_id": draft3_id,
            "facebook_page_id": ids["page_b"],
            "content": "Steal",
            "filename": "photo.png",
            "content_type": "image/png",
            "media_base64": tiny_png_b64,
        },
    ).status_code == 404

    active["user_id"] = ids["owner_a"]

    def fail_ambig(*_a, **_kw):
        raise MetaGraphError("Timed out after dispatch", category="ambiguous_timeout")

    monkeypatch.setattr(sp_api, "publish_facebook_page_media_upload", fail_ambig)
    r_ambig = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "draft_id": draft3_id,
            "facebook_page_id": ids["page_a1"],
            "content": "Timeout test",
            "filename": "photo.png",
            "content_type": "image/png",
            "media_base64": tiny_png_b64,
        },
    )
    assert r_ambig.status_code == 502
    with SessionLocal() as db:
        assert db.get(ScheduledPost, uuid.UUID(draft3_id)).status == "needs_review"

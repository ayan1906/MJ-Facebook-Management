import base64
from datetime import datetime, timedelta, timezone
import json
import uuid
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.database.base import Base
from app.database.session import get_db
from app.integrations.meta_graph import MetaGraphError, build_meta_oauth_url
from app.main import app
from app.models import (
    FacebookPage,
    SubscriptionPlan,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults


@pytest.fixture()
def mod_env(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with TestingSessionLocal() as db:
        seed_billing_defaults(db)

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
    monkeypatch.setattr(
        settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8")
    )
    monkeypatch.setattr(settings, "meta_app_id", "123456")
    monkeypatch.setattr(settings, "meta_app_secret", "secret")
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)
    monkeypatch.setattr(settings, "meta_comment_sync_enabled", False)
    monkeypatch.setattr(settings, "meta_messenger_sync_enabled", False)

    class _FakeSigningKey:
        key = public_key

    class _FakeJWKClient:
        def get_signing_key_from_jwt(self, _token):
            return _FakeSigningKey()

    monkeypatch.setattr("app.core.security._get_jwk_client", lambda _url: _FakeJWKClient())

    def make_headers(sub: uuid.UUID, email: str):
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": str(sub),
                "email": email,
                "aud": "authenticated",
                "iss": issuer,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "mod-post-key"},
        )
        return {"Authorization": f"Bearer {token}"}

    def create_user(email: str, ws_name: str, *, plan_slug: str = "free"):
        sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            ws = Workspace(name=ws_name, slug=f"ws-{uuid.uuid4().hex[:8]}", status="active")
            db.add(ws)
            db.flush()
            u = User(
                workspace_id=ws.id,
                supabase_user_id=sub,
                email=email,
                full_name=ws_name,
                role="customer_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            if plan_slug != "free":
                plan = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == plan_slug))
                now = datetime.now(timezone.utc)
                db.add(
                    WorkspaceSubscription(
                        workspace_id=ws.id,
                        plan_id=plan.id,
                        status="active",
                        billing_cycle="monthly",
                        starts_at=now,
                        expires_at=now + timedelta(days=30),
                    )
                )
            db.commit()
            return {
                "user_id": u.id,
                "workspace_id": ws.id,
                "email": email,
                "headers": make_headers(sub, email),
            }

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "create_user": create_user,
        }

    app.dependency_overrides.clear()
    engine.dispose()


def test_oauth_url_includes_pages_manage_posts(mod_env):
    url = build_meta_oauth_url("state-abc")
    assert "pages_manage_posts" in url
    assert "pages_manage_engagement" in url
    assert "pages_messaging" in url


def test_invited_moderator_joins_owner_workspace_and_publishes_real_fb_post(mod_env, monkeypatch):
    client = mod_env["client"]
    SessionLocal = mod_env["SessionLocal"]

    owner = mod_env["create_user"]("owner@brand.test", "Owner Brand", plan_slug="pro")
    mod = mod_env["create_user"]("mod@brand.test", "Mod Personal")
    viewer = mod_env["create_user"]("viewer@brand.test", "Viewer Personal")

    # Owner connects a Facebook Page with pages_manage_posts
    raw_page_token = "EAAB_OWNER_SECRET_TOKEN_XYZ"
    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id="fb_page_999",
            name="Brand Official Page",
            encrypted_page_access_token=encrypt_token(raw_page_token),
            granted_permissions=json.dumps([
                "pages_show_list",
                "pages_read_engagement",
                "pages_manage_engagement",
                "pages_messaging",
                "pages_manage_posts",
            ]),
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        page_no_perm = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id="fb_page_noperm",
            name="Legacy Page No Post Perm",
            encrypted_page_access_token=encrypt_token(raw_page_token),
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_engagement"]),
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        db.add_all([page, page_no_perm])
        db.commit()
        page_id = str(page.id)
        page_no_perm_id = str(page_no_perm.id)

    # Owner invites Moderator & Viewer
    inv_mod = client.post(
        "/api/v1/team/invitations",
        json={"email": "mod@brand.test", "role": "MODERATOR"},
        headers=owner["headers"],
    )
    assert inv_mod.status_code == 201
    mod_token = inv_mod.json()["invite_token_once"]

    inv_viewer = client.post(
        "/api/v1/team/invitations",
        json={"email": "viewer@brand.test", "role": "VIEWER"},
        headers=owner["headers"],
    )
    assert inv_viewer.status_code == 201
    viewer_token = inv_viewer.json()["invite_token_once"]

    # Moderator accepts invite -> auto-switched to Owner's workspace with MODERATOR role
    acc_mod = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": mod_token},
        headers=mod["headers"],
    )
    assert acc_mod.status_code == 200
    assert acc_mod.json()["switched_active_workspace"] is True
    assert acc_mod.json()["workspace_id"] == str(owner["workspace_id"])
    mod_member_id = acc_mod.json()["member"]["id"]

    # Verify Moderator sees Owner's workspace role (NOT OWNER!)
    ov_mod = client.get("/api/v1/team/overview", headers=mod["headers"])
    assert ov_mod.status_code == 200
    assert ov_mod.json()["role"] == "MODERATOR"
    assert ov_mod.json()["is_owner"] is False
    assert ov_mod.json()["permissions"]["can_manage_billing"] is False

    # Viewer accepts invite -> VIEWER role cannot publish or create posts (403)
    acc_viewer = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": viewer_token},
        headers=viewer["headers"],
    )
    assert acc_viewer.status_code == 200
    assert (
        client.post(
            "/api/v1/scheduled-posts/publish-now",
            json={"facebook_page_id": page_id, "content": "Viewer attempt"},
            headers=viewer["headers"],
        ).status_code
        == 403
    )

    # Capture mocked Meta publish call
    calls = []

    def fake_publish(fb_page_id, page_access_token, *, message, link=None, image_url=None):
        calls.append({
            "fb_page_id": fb_page_id,
            "has_owner_token": page_access_token == raw_page_token,
            "message": message,
            "link": link,
            "image_url": image_url,
        })
        return {"meta_post_id": f"fb_page_999_{12344 + len(calls)}", "raw_id": str(12344 + len(calls))}

    monkeypatch.setattr("app.api.v1.scheduled_posts.publish_facebook_page_post", fake_publish)

    # Page missing pages_manage_posts returns clear 403
    r_noperm = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={"facebook_page_id": page_no_perm_id, "content": "Should fail"},
        headers=mod["headers"],
    )
    assert r_noperm.status_code == 403
    assert "pages_manage_posts" in r_noperm.json()["detail"]

    # Moderator publishes a real post using Owner's encrypted token (never leaked in response!)
    r_pub = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={"facebook_page_id": page_id, "title": "Launch", "content": "Hello from Moderator!"},
        headers=mod["headers"],
    )
    assert r_pub.status_code == 201
    pub_body = r_pub.json()
    assert pub_body["status"] == "published"
    assert pub_body["meta_post_id"] == "fb_page_999_12345"
    assert raw_page_token not in r_pub.text
    assert len(calls) == 1
    assert calls[0]["fb_page_id"] == "fb_page_999"
    assert calls[0]["has_owner_token"] is True
    assert calls[0]["message"] == "Hello from Moderator!"

    # Moderator can save a draft and publish it via POST /{post_id}/publish
    r_draft = client.post(
        "/api/v1/scheduled-posts",
        json={
            "facebook_page_id": page_id,
            "content": "Draft post",
            "scheduled_for": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            "status": "draft",
        },
        headers=mod["headers"],
    )
    assert r_draft.status_code == 201
    draft_id = r_draft.json()["id"]
    r_pub_draft = client.post(f"/api/v1/scheduled-posts/{draft_id}/publish", headers=mod["headers"])
    assert r_pub_draft.status_code == 200
    assert r_pub_draft.json()["status"] == "published"
    assert len(calls) == 2

    # Meta failure marks post as failed and returns 502 cleanly
    def failing_publish(*_args, **_kwargs):
        raise MetaGraphError("Meta rejected post", category="permission_missing")

    monkeypatch.setattr("app.api.v1.scheduled_posts.publish_facebook_page_post", failing_publish)
    r_fail = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={"facebook_page_id": page_id, "content": "Fail test"},
        headers=mod["headers"],
    )
    assert r_fail.status_code == 502

    # Removing the moderator immediately revokes their posting access (403)
    assert (
        client.delete(f"/api/v1/team/members/{mod_member_id}", headers=owner["headers"]).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/scheduled-posts/publish-now",
            json={"facebook_page_id": page_id, "content": "After removal"},
            headers=mod["headers"],
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "raw_perms,expected_status",
    [
        (json.dumps(["pages_show_list", "pages_manage_posts"]), 201),
        (json.dumps(["  PAGES_MANAGE_POSTS  ", "pages_show_list"]), 201),
        ("pages_show_list, pages_manage_posts", 201),
        ("pages_show_list, PAGES_MANAGE_POSTS ", 201),
        (json.dumps(["pages_show_list", "pages_manage_engagement"]), 403),
        (json.dumps([]), 403),
        ("", 403),
        (None, 403),
        ('["pages_manage_posts', 403),
        ('{"pages_manage_posts": true}', 403),
        ("pages_show_list,pages_messaging", 403),
    ],
)
def test_publish_permission_parsing_formats_and_fail_closed(
    mod_env, monkeypatch, raw_perms, expected_status
):
    client = mod_env["client"]
    SessionLocal = mod_env["SessionLocal"]
    owner = mod_env["create_user"]("perm-owner@brand.test", "Perm Owner", plan_slug="pro")

    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id=f"fb_perm_{uuid.uuid4().hex[:8]}",
            name="Perm Test Page",
            encrypted_page_access_token=encrypt_token("EAAB_PERM_TEST_TOKEN"),
            granted_permissions=raw_perms,
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        db.add(page)
        db.commit()
        page_id = str(page.id)

    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.publish_facebook_page_post",
        lambda *_args, **_kwargs: {"meta_post_id": "fb_meta_1", "raw_id": "1"},
    )

    resp = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={"facebook_page_id": page_id, "content": "Permission test post"},
        headers=owner["headers"],
    )
    assert resp.status_code == expected_status
    if expected_status == 403:
        assert "pages_manage_posts" in resp.json()["detail"]


def test_scheduled_for_rejects_past_dates_in_asia_dhaka(mod_env):
    client = mod_env["client"]
    dhaka = ZoneInfo("Asia/Dhaka")
    owner = mod_env["create_user"]("sched-owner@brand.test", "Schedule Owner", plan_slug="pro")

    past_aware = (datetime.now(dhaka) - timedelta(minutes=5)).isoformat()
    past_naive = (datetime.now(dhaka) - timedelta(hours=1)).replace(tzinfo=None).isoformat()
    future_aware = (datetime.now(dhaka) + timedelta(hours=2)).isoformat()
    future_naive = (datetime.now(dhaka) + timedelta(hours=3)).replace(tzinfo=None).isoformat()

    # Past aware timestamp rejected on create
    r_past = client.post(
        "/api/v1/scheduled-posts",
        json={"content": "Past aware", "scheduled_for": past_aware, "status": "scheduled"},
        headers=owner["headers"],
    )
    assert r_past.status_code == 400
    assert "future" in r_past.json()["detail"].lower()
    assert "asia/dhaka" in r_past.json()["detail"].lower()

    # Past naive Asia/Dhaka timestamp rejected on create
    r_past_naive = client.post(
        "/api/v1/scheduled-posts",
        json={"content": "Past naive", "scheduled_for": past_naive, "status": "draft"},
        headers=owner["headers"],
    )
    assert r_past_naive.status_code == 400

    # Future aware schedule succeeds
    r_ok = client.post(
        "/api/v1/scheduled-posts",
        json={"content": "Future aware", "scheduled_for": future_aware, "status": "scheduled"},
        headers=owner["headers"],
    )
    assert r_ok.status_code == 201
    post_id = r_ok.json()["id"]

    # Past timestamp rejected on update
    r_patch_past = client.patch(
        f"/api/v1/scheduled-posts/{post_id}",
        json={"scheduled_for": past_aware},
        headers=owner["headers"],
    )
    assert r_patch_past.status_code == 400
    assert "future" in r_patch_past.json()["detail"].lower()

    # Future naive Asia/Dhaka timestamp succeeds on update
    r_patch_ok = client.patch(
        f"/api/v1/scheduled-posts/{post_id}",
        json={"scheduled_for": future_naive},
        headers=owner["headers"],
    )
    assert r_patch_ok.status_code == 200


def test_publish_existing_post_distinguishes_text_image_and_link(mod_env, monkeypatch):
    client = mod_env["client"]
    SessionLocal = mod_env["SessionLocal"]
    owner = mod_env["create_user"]("media-owner@brand.test", "Media Owner", plan_slug="pro")

    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id="fb_media_page",
            name="Media Page",
            encrypted_page_access_token=encrypt_token("EAAB_MEDIA_TOKEN"),
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        db.add(page)
        db.commit()
        page_id = str(page.id)

    recorded = []

    def fake_publish(fb_page_id, _token, *, message, link=None, image_url=None):
        recorded.append({"message": message, "link": link, "image_url": image_url})
        return {"meta_post_id": f"{fb_page_id}_{len(recorded)}", "raw_id": str(len(recorded))}

    monkeypatch.setattr("app.api.v1.scheduled_posts.publish_facebook_page_post", fake_publish)
    future_iso = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    cases = [
        ("Text only", None, None, None),
        ("Photo post", "https://cdn.example.com/banner.jpg", "https://cdn.example.com/banner.jpg", None),
        ("Query photo", "https://images.example.com/asset?id=12&format=webp", "https://images.example.com/asset?id=12&format=webp", None),
        ("Link post", "https://example.com/blog/launch-offer", None, "https://example.com/blog/launch-offer"),
    ]

    for idx, (label, media_url, expected_img, expected_link) in enumerate(cases):
        r_create = client.post(
            "/api/v1/scheduled-posts",
            json={
                "facebook_page_id": page_id,
                "content": label,
                "media_url": media_url,
                "scheduled_for": future_iso,
                "status": "draft",
            },
            headers=owner["headers"],
        )
        assert r_create.status_code == 201
        post_id = r_create.json()["id"]

        r_pub = client.post(f"/api/v1/scheduled-posts/{post_id}/publish", headers=owner["headers"])
        assert r_pub.status_code == 200
        assert recorded[idx]["message"] == label
        assert recorded[idx]["image_url"] == expected_img
        assert recorded[idx]["link"] == expected_link


def test_publish_media_upload_image_video_and_validation(mod_env, monkeypatch):
    client = mod_env["client"]
    SessionLocal = mod_env["SessionLocal"]
    owner = mod_env["create_user"]("upload-owner@brand.test", "Upload Owner", plan_slug="pro")

    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id="fb_upload_page",
            name="Upload Page",
            encrypted_page_access_token=encrypt_token("EAAB_UPLOAD_TOKEN"),
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        db.add(page)
        db.commit()
        page_id = str(page.id)

    uploads = []

    def fake_upload(
        fb_page_id,
        _token,
        *,
        media_bytes,
        filename,
        content_type,
        media_kind,
        message="",
        title=None,
        scheduled_publish_time=None,
    ):
        uploads.append({
            "fb_page_id": fb_page_id,
            "size": len(media_bytes),
            "filename": filename,
            "content_type": content_type,
            "media_kind": media_kind,
            "message": message,
            "scheduled_publish_time": scheduled_publish_time,
        })
        return {"meta_post_id": f"{fb_page_id}_up_{len(uploads)}", "raw_id": str(len(uploads))}

    monkeypatch.setattr("app.api.v1.scheduled_posts.publish_facebook_page_media_upload", fake_upload)

    # Unsupported MIME rejected
    r_bad = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": page_id,
            "filename": "notes.txt",
            "content_type": "text/plain",
            "media_base64": base64.b64encode(b"hello").decode("ascii"),
        },
        headers=owner["headers"],
    )
    assert r_bad.status_code == 400

    # Image upload succeeds
    r_img = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": page_id,
            "content": "Fresh photo",
            "filename": "offer.png",
            "content_type": "image/png",
            "media_base64": base64.b64encode(b"fake-png-bytes").decode("ascii"),
        },
        headers=owner["headers"],
    )
    assert r_img.status_code == 201
    assert r_img.json()["status"] == "published"
    assert r_img.json()["meta_post_id"] == "fb_upload_page_up_1"
    assert "EAAB_UPLOAD_TOKEN" not in r_img.text

    # Video upload succeeds
    r_vid = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": page_id,
            "title": "Demo reel",
            "content": "Watch this",
            "filename": "clip.mp4",
            "content_type": "video/mp4",
            "media_base64": base64.b64encode(b"fake-mp4-bytes").decode("ascii"),
        },
        headers=owner["headers"],
    )
    assert r_vid.status_code == 201
    assert r_vid.json()["meta_post_id"] == "fb_upload_page_up_2"

    # Native scheduled image upload rejects < 10 minutes ahead
    too_soon = (datetime.now(timezone.utc) + timedelta(minutes=3)).isoformat()
    r_soon = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": page_id,
            "content": "Too soon",
            "filename": "soon.jpg",
            "content_type": "image/jpeg",
            "media_base64": base64.b64encode(b"fake-jpg-bytes").decode("ascii"),
            "scheduled_for": too_soon,
            "status": "scheduled",
        },
        headers=owner["headers"],
    )
    assert r_soon.status_code == 400
    assert "10 minutes" in r_soon.json()["detail"]

    # Native scheduled image upload succeeds (>= 10 min ahead) and worker skips it
    later_dt = datetime.now(timezone.utc) + timedelta(hours=2)
    r_sched = client.post(
        "/api/v1/scheduled-posts/publish-media-now",
        json={
            "facebook_page_id": page_id,
            "content": "Scheduled native photo",
            "filename": "later.jpg",
            "content_type": "image/jpeg",
            "media_base64": base64.b64encode(b"fake-jpg-bytes").decode("ascii"),
            "scheduled_for": later_dt.isoformat(),
            "status": "scheduled",
        },
        headers=owner["headers"],
    )
    assert r_sched.status_code == 201
    sched_body = r_sched.json()
    assert sched_body["status"] == "scheduled"
    assert sched_body["published_at"] is None
    assert sched_body["meta_post_id"] == "fb_upload_page_up_3"
    assert len(uploads) == 3
    assert uploads[0]["media_kind"] == "image"
    assert uploads[0]["scheduled_publish_time"] is None
    assert uploads[1]["media_kind"] == "video"
    assert uploads[1]["scheduled_publish_time"] is None
    assert uploads[2]["media_kind"] == "image"
    assert uploads[2]["scheduled_publish_time"] == int(later_dt.timestamp())

    # Confirm scheduled_post_worker skips natively scheduled posts (meta_post_id already set)
    from app.workers import scheduled_post_worker as worker
    stats = worker.run_worker_cycle(
        SessionLocal,
        worker_id="skip-native",
        now=later_dt + timedelta(minutes=5),
    )
    assert stats["claimed"] == 0


def test_edit_and_delete_post_sync_with_facebook(mod_env, monkeypatch):
    client = mod_env["client"]
    SessionLocal = mod_env["SessionLocal"]
    owner = mod_env["create_user"]("sync-owner@brand.test", "Sync Owner", plan_slug="pro")

    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id="fb_sync_page",
            name="Sync Page",
            encrypted_page_access_token=encrypt_token("EAAB_SYNC_TOKEN"),
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        db.add(page)
        db.commit()
        page_id = str(page.id)

    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.publish_facebook_page_post",
        lambda *_a, **_kw: {"meta_post_id": "fb_sync_page_777", "raw_id": "777"},
    )
    r_pub = client.post(
        "/api/v1/scheduled-posts/publish-now",
        json={"facebook_page_id": page_id, "content": "Original caption"},
        headers=owner["headers"],
    )
    assert r_pub.status_code == 201
    post_id = r_pub.json()["id"]

    updated_calls = []
    deleted_calls = []

    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.update_facebook_page_post",
        lambda fb_id, _tok, *, message=None, scheduled_publish_time=None: (
            updated_calls.append((fb_id, message, scheduled_publish_time)) or {"success": True}
        ),
    )
    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.delete_facebook_page_post",
        lambda fb_id, _tok: (deleted_calls.append(fb_id) or True),
    )

    # Editing caption syncs to Facebook
    r_patch = client.patch(
        f"/api/v1/scheduled-posts/{post_id}",
        json={"content": "Updated caption on FB"},
        headers=owner["headers"],
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["updated_on_facebook"] is True
    assert updated_calls == [("fb_sync_page_777", "Updated caption on FB", None)]

    # Deleting post deletes on Facebook too
    r_del = client.delete(f"/api/v1/scheduled-posts/{post_id}", headers=owner["headers"])
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True
    assert r_del.json()["deleted_on_facebook"] is True
    assert deleted_calls == ["fb_sync_page_777"]


def test_sync_due_native_scheduled_posts_marks_uploaded(mod_env, monkeypatch):
    from app.models.scheduled_post import ScheduledPost

    client = mod_env["client"]
    SessionLocal = mod_env["SessionLocal"]
    owner = mod_env["create_user"]("due-owner@brand.test", "Due Owner", plan_slug="pro")
    past_dt = datetime.now(timezone.utc) - timedelta(minutes=5)

    with SessionLocal() as db:
        page = FacebookPage(
            workspace_id=owner["workspace_id"],
            connected_by_user_id=owner["user_id"],
            fb_page_id="fb_due_page",
            name="Due Page",
            encrypted_page_access_token=encrypt_token("EAAB_DUE_TOKEN"),
            granted_permissions=json.dumps(["pages_show_list", "pages_manage_posts"]),
            connection_status="connected",
            is_connected=True,
            token_is_valid=True,
        )
        db.add(page)
        db.flush()
        released_post = ScheduledPost(
            workspace_id=owner["workspace_id"],
            facebook_page_id=page.id,
            created_by_user_id=owner["user_id"],
            content="Released by Meta",
            scheduled_for=past_dt,
            status="scheduled",
            meta_post_id="122106479451592703",
        )
        still_waiting_post = ScheduledPost(
            workspace_id=owner["workspace_id"],
            facebook_page_id=page.id,
            created_by_user_id=owner["user_id"],
            content="Still waiting on Meta",
            scheduled_for=past_dt,
            status="scheduled",
            meta_post_id="999999999999",
        )
        db.add_all([released_post, still_waiting_post])
        db.commit()
        released_id = str(released_post.id)
        waiting_id = str(still_waiting_post.id)

    # Meta reports only 999999999999 is still in /scheduled_posts (full page_post format)
    monkeypatch.setattr(
        "app.api.v1.scheduled_posts.list_facebook_page_scheduled_post_ids",
        lambda _page_id, _tok: {"fb_due_page_999999999999", "999999999999"},
    )

    r_pub = client.get("/api/v1/scheduled-posts?status=published", headers=owner["headers"])
    assert r_pub.status_code == 200
    pub_ids = [row["id"] for row in r_pub.json()["items"]]
    assert released_id in pub_ids
    assert waiting_id not in pub_ids

    r_sched = client.get("/api/v1/scheduled-posts?status=scheduled", headers=owner["headers"])
    assert r_sched.status_code == 200
    sched_ids = [row["id"] for row in r_sched.json()["items"]]
    assert waiting_id in sched_ids
    assert released_id not in sched_ids

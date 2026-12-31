from datetime import date, datetime, timedelta, timezone
import json
import uuid

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.database.base import Base
from app.database.session import get_db
from app.integrations.meta_graph import MetaGraphError
from app.main import app
from app.models import FacebookPage, User, Workspace
from app.services.meta_insights_service import clear_insights_cache
from app.services.usage_service import DHAKA_TZ


@pytest.fixture()
def meta_analytics_env(monkeypatch):
    clear_insights_cache()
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
    monkeypatch.setattr(
        settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8")
    )
    monkeypatch.setattr(settings, "meta_health_monitor_enabled", False)
    monkeypatch.setattr(settings, "meta_comment_sync_enabled", False)
    monkeypatch.setattr(settings, "meta_messenger_sync_enabled", False)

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
            headers={"kid": "meta-analytics-key"},
        )

    def create_user(*, role: str, email: str, ws_name: str, workspace_id: uuid.UUID | None = None):
        sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            if workspace_id is None:
                ws = Workspace(name=ws_name, slug=f"ws-{uuid.uuid4().hex[:8]}", status="active")
                db.add(ws)
                db.flush()
                ws_id = ws.id
            else:
                ws_id = workspace_id
            u = User(
                workspace_id=ws_id,
                supabase_user_id=sub,
                email=email,
                full_name=ws_name,
                role=role,
                status="active",
                is_active=True,
            )
            db.add(u)
            db.commit()
            token = make_token(str(sub), email)
            return {
                "user_id": u.id,
                "workspace_id": ws_id,
                "email": email,
                "headers": {"Authorization": f"Bearer {token}"},
            }

    def add_page(
        *,
        workspace_id: uuid.UUID,
        fb_page_id: str,
        name: str,
        token: str = "EAAB_SECRET_PAGE_TOKEN_XYZ",
        permissions: list[str] | str | None = None,
        is_connected: bool = True,
        connection_status: str = "connected",
        token_is_valid: bool | None = True,
    ) -> uuid.UUID:
        with TestingSessionLocal() as db:
            raw_perms: str | None
            if isinstance(permissions, list):
                raw_perms = json.dumps(permissions)
            elif permissions is None:
                raw_perms = json.dumps(["pages_show_list", "pages_read_engagement", "read_insights"])
            else:
                raw_perms = permissions
            p = FacebookPage(
                workspace_id=workspace_id,
                fb_page_id=fb_page_id,
                name=name,
                encrypted_page_access_token=encrypt_token(token) if token else None,
                granted_permissions=raw_perms,
                is_connected=is_connected,
                connection_status=connection_status,
                token_is_valid=token_is_valid,
            )
            db.add(p)
            db.commit()
            return p.id

    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionLocal": TestingSessionLocal,
            "create_user": create_user,
            "add_page": add_page,
        }

    clear_insights_cache()
    app.dependency_overrides.clear()
    engine.dispose()


def _today_dhaka() -> date:
    return datetime.now(DHAKA_TZ).date()


def _install_standard_mocks(monkeypatch, *, secret_token: str = "EAAB_SECRET_PAGE_TOKEN_XYZ"):
    today = _today_dhaka()
    yesterday = today - timedelta(days=1)
    prev_day = today - timedelta(days=7)
    calls = {"profile": 0, "page_insights": 0, "posts": 0, "post_insights": 0}

    def fake_profile(fb_page_id, token):
        assert token == secret_token or token.startswith("EAAB_")
        calls["profile"] += 1
        if fb_page_id == "fb_b1":
            return {
                "fb_page_id": fb_page_id,
                "name": "Workspace B Secret Page",
                "followers_count": 99999,
                "fan_count": 88888,
                "link": "https://facebook.com/ws-b",
                "picture_url": "https://img.test/b.png",
            }
        return {
            "fb_page_id": fb_page_id,
            "name": "=Shop A Flagship" if fb_page_id == "fb_a1" else "Shop A Outlet",
            "followers_count": 1250 if fb_page_id == "fb_a1" else 400,
            "fan_count": 1200 if fb_page_id == "fb_a1" else 380,
            "link": f"https://facebook.com/{fb_page_id}",
            "picture_url": f"https://img.test/{fb_page_id}.png",
        }

    def fake_page_insights(fb_page_id, token, *, since_date, until_date, metrics):
        calls["page_insights"] += 1
        # Return previous period vs current period
        if since_date < today - timedelta(days=6):
            return {
                "metrics": {
                    "page_views_total": [{"date": prev_day.isoformat(), "end_time": "", "value": 80}],
                    "page_total_media_view_unique": [{"date": prev_day.isoformat(), "end_time": "", "value": 400}],
                    "page_media_view": [{"date": prev_day.isoformat(), "end_time": "", "value": 700}],
                    "page_post_engagements": [{"date": prev_day.isoformat(), "end_time": "", "value": 50}],
                    "page_follows": [
                        {"date": (prev_day - timedelta(days=1)).isoformat(), "end_time": "", "value": 1200},
                        {"date": prev_day.isoformat(), "end_time": "", "value": 1210},
                    ],
                },
                "unavailable_reasons": {},
                "error": None,
            }
        return {
            "metrics": {
                "page_views_total": [
                    {"date": yesterday.isoformat(), "end_time": "", "value": 100},
                    {"date": today.isoformat(), "end_time": "", "value": 50},
                ],
                "page_total_media_view_unique": [
                    {"date": yesterday.isoformat(), "end_time": "", "value": 500},
                    {"date": today.isoformat(), "end_time": "", "value": 300},
                ],
                "page_media_view": [
                    {"date": yesterday.isoformat(), "end_time": "", "value": 900},
                    {"date": today.isoformat(), "end_time": "", "value": 600},
                ],
                "page_post_engagements": [
                    {"date": yesterday.isoformat(), "end_time": "", "value": 80},
                    {"date": today.isoformat(), "end_time": "", "value": 40},
                ],
                "page_follows": [
                    {"date": yesterday.isoformat(), "end_time": "", "value": 1230},
                    {"date": today.isoformat(), "end_time": "", "value": 1250},
                ],
            },
            "unavailable_reasons": {},
            "error": None,
        }

    def fake_posts(fb_page_id, token, *, since_ts=None, until_ts=None, limit=50, max_pages=5):
        calls["posts"] += 1
        if fb_page_id == "fb_b1":
            return [
                {
                    "id": "fb_b1_secret_post",
                    "message": "Top secret WS B post",
                    "story": None,
                    "created_time": datetime.now(timezone.utc).isoformat(),
                    "permalink_url": "https://facebook.com/ws-b/post1",
                    "full_picture": None,
                    "attachments": None,
                    "shares_count": 50,
                    "reactions_count": 200,
                    "comments_count": 40,
                }
            ]
        t_now = datetime.now(DHAKA_TZ).replace(hour=12, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        t_prev = t_now - timedelta(days=1)
        return [
            {
                "id": "p_high_reach",
                "message": "=Flash Sale Launch!",
                "story": None,
                "created_time": t_now.isoformat(),
                "permalink_url": "https://facebook.com/p1",
                "full_picture": "https://img.test/p1.png",
                "attachments": {"data": [{"media_type": "photo", "type": "photo"}]},
                "shares_count": 20,
                "reactions_count": 100,
                "comments_count": 30,
            },
            {
                "id": "p_no_reach",
                "message": "Zero reach test post",
                "story": None,
                "created_time": t_prev.isoformat(),
                "permalink_url": "https://facebook.com/p2",
                "full_picture": None,
                "attachments": {"data": [{"media_type": "video", "type": "video_inline"}]},
                "shares_count": 5,
                "reactions_count": 15,
                "comments_count": 5,
            },
            {
                "id": "p_missing_insights",
                "message": "Missing insights & shares post",
                "story": None,
                "created_time": t_prev.isoformat(),
                "permalink_url": "https://facebook.com/p3",
                "full_picture": None,
                "attachments": None,
                "shares_count": None,
                "reactions_count": 10,
                "comments_count": 2,
            },
            {
                "id": "p_mid_reach",
                "message": "Mid promo announcement",
                "story": None,
                "created_time": t_now.isoformat(),
                "permalink_url": "https://facebook.com/p4",
                "full_picture": None,
                "attachments": None,
                "shares_count": 4,
                "reactions_count": 30,
                "comments_count": 6,
            },
        ]

    def fake_post_insights(meta_post_id, token, metrics):
        calls["post_insights"] += 1
        data = {
            "p_high_reach": ({"post_total_media_view_unique": 1000, "post_media_view": 1800}, {}),
            "p_no_reach": ({"post_total_media_view_unique": 0, "post_media_view": 500}, {}),
            "p_missing_insights": (
                {"post_total_media_view_unique": None, "post_media_view": None},
                {
                    "post_total_media_view_unique": "Deprecated or unavailable on this post.",
                    "post_media_view": "Metric unavailable on this post.",
                },
            ),
            "p_mid_reach": ({"post_total_media_view_unique": 400, "post_media_view": 600}, {}),
            "fb_b1_secret_post": ({"post_total_media_view_unique": 5000, "post_media_view": 8000}, {}),
        }
        m, u = data.get(meta_post_id, ({}, {}))
        return {"meta_post_id": meta_post_id, "metrics": m, "unavailable_reasons": u, "error": None}

    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_profile_metrics", fake_profile)
    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_insights", fake_page_insights)
    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_published_posts", fake_posts)
    monkeypatch.setattr("app.services.meta_insights_service.fetch_post_insights", fake_post_insights)
    return calls


def test_rbac_workspace_isolation_and_secret_safety(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    _install_standard_mocks(monkeypatch)

    super_admin = meta_analytics_env["create_user"](role="super_admin", email="sa@mj.test", ws_name="Admin")
    ws_a = meta_analytics_env["create_user"](role="customer_admin", email="owner@a.test", ws_name="WS A")
    ws_a_viewer = meta_analytics_env["create_user"](
        role="viewer",
        email="viewer@a.test",
        ws_name="WS A Viewer",
        workspace_id=ws_a["workspace_id"],
    )
    ws_a_mod = meta_analytics_env["create_user"](
        role="moderator",
        email="mod@a.test",
        ws_name="WS A Mod",
        workspace_id=ws_a["workspace_id"],
    )
    ws_b = meta_analytics_env["create_user"](role="customer_admin", email="owner@b.test", ws_name="WS B")

    page_a = meta_analytics_env["add_page"](workspace_id=ws_a["workspace_id"], fb_page_id="fb_a1", name="Shop A")
    page_b = meta_analytics_env["add_page"](workspace_id=ws_b["workspace_id"], fb_page_id="fb_b1", name="Shop B")

    endpoints = [
        "/api/v1/analytics/pages",
        "/api/v1/analytics/posts",
        "/api/v1/analytics/posts/top",
        "/api/v1/analytics/posts/p_high_reach",
        "/api/v1/analytics/engagement",
        "/api/v1/analytics/export?scope=pages",
    ]
    for path in endpoints:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=super_admin["headers"]).status_code == 403

    # Customer workspace roles (viewer, moderator) allowed read
    assert client.get("/api/v1/analytics/pages", headers=ws_a_viewer["headers"]).status_code == 200
    assert client.get("/api/v1/analytics/posts", headers=ws_a_mod["headers"]).status_code == 200

    # Cross-workspace page_id -> 404 on every endpoint
    for path in [
        f"/api/v1/analytics/pages?page_id={page_b}",
        f"/api/v1/analytics/posts?page_id={page_b}",
        f"/api/v1/analytics/posts/top?page_id={page_b}",
        f"/api/v1/analytics/posts/fb_b1_secret_post",
        f"/api/v1/analytics/posts/p_high_reach?page_id={page_b}",
        f"/api/v1/analytics/engagement?page_id={page_b}",
        f"/api/v1/analytics/export?scope=pages&page_id={page_b}",
        f"/api/v1/analytics/export?scope=posts&page_id={page_b}",
        f"/api/v1/analytics/export?scope=full&page_id={page_b}",
    ]:
        resp = client.get(path, headers=ws_a["headers"])
        assert resp.status_code == 404, f"Expected 404 for {path}, got {resp.status_code}"

    # Ensure zero leak of WS B data or Page access tokens
    r_ok = client.get(f"/api/v1/analytics/pages?page_id={page_a}", headers=ws_a["headers"])
    assert r_ok.status_code == 200
    assert "Workspace B Secret Page" not in r_ok.text
    assert "EAAB_SECRET_PAGE_TOKEN_XYZ" not in r_ok.text
    assert "encrypted_page_access_token" not in r_ok.text


def test_page_overview_engagement_formulas_and_no_impression_fallback(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    _install_standard_mocks(monkeypatch)
    ws = meta_analytics_env["create_user"](role="customer_admin", email="a@shop.test", ws_name="Shop A")
    meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_a1", name="Shop A")

    # 1) Page Overview
    r_pages = client.get("/api/v1/analytics/pages?range=7d", headers=ws["headers"])
    assert r_pages.status_code == 200
    body = r_pages.json()
    assert body["timezone"] == "Asia/Dhaka"
    ov = body["overview"]["metrics"]
    assert ov["views"] == 150
    assert ov["reach"] == 800
    assert ov["impressions"] == 1500
    assert ov["engagement"] == 120
    # Current follower_count strictly distinct from follower_growth!
    assert ov["follower_count"] == 1250
    assert ov["follower_growth"] == 20
    # Previous period comparison
    assert body["overview"]["comparison"]["reach"]["current"] == 800
    assert body["overview"]["comparison"]["reach"]["previous"] == 400
    assert body["overview"]["comparison"]["reach"]["delta"] == 400
    assert body["overview"]["comparison"]["reach"]["delta_pct"] == 100.0
    assert len(body["daily_trends"]) == 7
    assert "metric_availability" in body
    assert len(body["metric_availability"]["deprecated_metrics"]) >= 1

    # 2) Post Detail: verify honest None & NO fallback to impressions when reach is 0 or None
    r_zero = client.get("/api/v1/analytics/posts/p_no_reach?range=7d", headers=ws["headers"])
    assert r_zero.status_code == 200
    z_post = r_zero.json()["post"]
    assert z_post["reach"] == 0
    assert z_post["impressions"] == 500
    assert z_post["total_engagement"] == 25  # 15 + 5 + 5
    assert z_post["engagement_rate"] is None  # NEVER fallback to impressions!
    assert "impressions" in z_post["unavailable_reasons"]["engagement_rate"].lower()
    assert r_zero.json()["engagement_breakdown"]["rate_unavailable_reason"] is not None

    r_miss = client.get("/api/v1/analytics/posts/p_missing_insights?range=7d", headers=ws["headers"])
    assert r_miss.status_code == 200
    m_post = r_miss.json()["post"]
    assert m_post["reach"] is None  # NEVER 0!
    assert m_post["shares"] is None  # NEVER 0!
    assert m_post["total_engagement"] is None
    assert m_post["engagement_rate"] is None

    # 3) Engagement Endpoint: matched numerator/denominator (only p_high_reach and p_mid_reach)
    r_eng = client.get("/api/v1/analytics/engagement?range=7d", headers=ws["headers"])
    assert r_eng.status_code == 200
    eng = r_eng.json()
    s = eng["summary"]
    assert s["posts_count"] == 4
    assert s["reactions"] == 155  # 100 + 15 + 10 + 30
    assert s["comments"] == 43  # 30 + 5 + 2 + 6
    assert s["shares"] == 29  # 20 + 5 + 4 (None excluded cleanly)
    assert s["reach"] == 1400  # 1000 + 0 + 400
    assert s["total_engagement"] == 215  # 150 + 25 + 40 (p_missing_insights excluded)
    assert s["matched_posts_for_rate"] == 2  # p_high_reach (150/1000) + p_mid_reach (40/400)
    # Matched rate = (150 + 40) / (1000 + 400) * 100 = 190 / 1400 * 100 = 13.57
    assert s["engagement_rate"] == 13.57
    assert len(eng["daily_engagement"]) == 7


def test_posts_search_sort_none_last_pagination_and_top_10(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    _install_standard_mocks(monkeypatch)
    ws = meta_analytics_env["create_user"](role="customer_admin", email="s@shop.test", ws_name="Sort Shop")
    meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_a1", name="Shop A")

    # Sort DESC by reach -> p_high_reach (1000), p_mid_reach (400), p_no_reach (0), p_missing_insights (None LAST!)
    r_desc = client.get("/api/v1/analytics/posts?range=7d&sort=reach&order=desc", headers=ws["headers"])
    assert r_desc.status_code == 200
    ids_desc = [p["meta_post_id"] for p in r_desc.json()["items"]]
    assert ids_desc == ["p_high_reach", "p_mid_reach", "p_no_reach", "p_missing_insights"]

    # Sort ASC by reach -> p_no_reach (0), p_mid_reach (400), p_high_reach (1000), p_missing_insights (None STILL LAST!)
    r_asc = client.get("/api/v1/analytics/posts?range=7d&sort=reach&order=asc", headers=ws["headers"])
    assert r_asc.status_code == 200
    ids_asc = [p["meta_post_id"] for p in r_asc.json()["items"]]
    assert ids_asc == ["p_no_reach", "p_mid_reach", "p_high_reach", "p_missing_insights"]

    # Pagination + exact total
    r_p1 = client.get("/api/v1/analytics/posts?range=7d&sort=reach&order=desc&page=1&page_size=2", headers=ws["headers"])
    assert r_p1.status_code == 200
    b1 = r_p1.json()
    assert b1["total"] == 4
    assert b1["pagination"] == {"page": 1, "page_size": 2, "total": 4, "total_pages": 2, "has_next": True, "has_prev": False}
    assert [p["meta_post_id"] for p in b1["items"]] == ["p_high_reach", "p_mid_reach"]

    # Search filter
    r_search = client.get("/api/v1/analytics/posts?range=7d&search=Flash", headers=ws["headers"])
    assert r_search.status_code == 200
    assert r_search.json()["total"] == 1
    assert r_search.json()["items"][0]["meta_post_id"] == "p_high_reach"

    # Top posts by engagement_rate -> excludes BOTH p_no_reach (None) and p_missing_insights (None)!
    r_top = client.get("/api/v1/analytics/posts/top?range=7d&metric=engagement_rate&limit=10", headers=ws["headers"])
    assert r_top.status_code == 200
    top_body = r_top.json()
    assert [p["meta_post_id"] for p in top_body["items"]] == ["p_high_reach", "p_mid_reach"]
    assert top_body["excluded_counts"]["engagement_rate"] == 2

    # All leaderboards when metric omitted
    r_top_all = client.get("/api/v1/analytics/posts/top?range=7d&limit=10", headers=ws["headers"])
    assert r_top_all.status_code == 200
    assert set(r_top_all.json()["leaderboards"].keys()) == {
        "reach",
        "reactions",
        "comments",
        "shares",
        "engagement_rate",
    }

    # Invalid query params -> 400
    assert client.get("/api/v1/analytics/posts?sort=invalid", headers=ws["headers"]).status_code == 400
    assert client.get("/api/v1/analytics/posts?order=sideways", headers=ws["headers"]).status_code == 400
    assert client.get("/api/v1/analytics/posts/top?metric=nope", headers=ws["headers"]).status_code == 400
    assert client.get("/api/v1/analytics/pages?range=custom", headers=ws["headers"]).status_code == 400


def test_meta_errors_expired_token_permissions_5258005_and_rate_limit(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    ws = meta_analytics_env["create_user"](role="customer_admin", email="err@shop.test", ws_name="Err Shop")
    p_190 = meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_190", name="Expired Page")
    p_525 = meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_525", name="Blocked Page")
    p_perm = meta_analytics_env["add_page"](
        workspace_id=ws["workspace_id"],
        fb_page_id="fb_perm",
        name="Missing Perm Page",
        permissions=["pages_show_list", "pages_read_engagement"],  # missing read_insights!
    )
    p_rl = meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_rl", name="Rate Limited Page")

    def fake_profile(fb_page_id, _token):
        if fb_page_id == "fb_190":
            raise MetaGraphError("Token expired", code=190, category="needs_reauth")
        if fb_page_id == "fb_525":
            raise MetaGraphError("Blocked", code=200, subcode=5258005, category="app_access_blocked")
        if fb_page_id == "fb_rl":
            raise MetaGraphError("Rate limit", code=17, category="temporary_error")
        return {
            "fb_page_id": fb_page_id,
            "name": "Missing Perm Page",
            "followers_count": 300,
            "fan_count": 290,
            "link": None,
            "picture_url": None,
        }

    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_profile_metrics", fake_profile)
    monkeypatch.setattr(
        "app.services.meta_insights_service.fetch_page_published_posts",
        lambda *_a, **_kw: [],
    )
    monkeypatch.setattr(
        "app.services.meta_insights_service.fetch_page_insights",
        lambda *_a, **_kw: (_ for _ in ()).throw(MetaGraphError("Rate limit", code=17, category="temporary_error")),
    )

    r_190 = client.get(f"/api/v1/analytics/pages?page_id={p_190}", headers=ws["headers"])
    assert r_190.status_code == 200
    b_190 = r_190.json()
    assert b_190["pages"][0]["status"] == "needs_reauth"
    assert b_190["pages"][0]["metrics"]["reach"] is None  # NEVER 0!
    assert "expired" in b_190["pages"][0]["error_message"].lower()

    r_525 = client.get(f"/api/v1/analytics/pages?page_id={p_525}", headers=ws["headers"])
    assert r_525.status_code == 200
    assert r_525.json()["pages"][0]["status"] == "app_access_blocked"
    assert "5258005" in r_525.json()["pages"][0]["error_message"]

    r_perm = client.get(f"/api/v1/analytics/pages?page_id={p_perm}", headers=ws["headers"])
    assert r_perm.status_code == 200
    b_perm = r_perm.json()
    assert b_perm["pages"][0]["status"] == "permission_missing"
    assert b_perm["pages"][0]["metrics"]["follower_count"] == 300
    assert b_perm["pages"][0]["metrics"]["reach"] is None
    assert "read_insights" in b_perm["pages"][0]["unavailable_reasons"]["reach"]

    # Transient rate limit MUST NOT be cached
    rl_calls = {"n": 0}
    orig_profile = fake_profile

    def counting_profile(fb_page_id, tok):
        if fb_page_id == "fb_rl":
            rl_calls["n"] += 1
        return orig_profile(fb_page_id, tok)

    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_profile_metrics", counting_profile)
    r_rl1 = client.get(f"/api/v1/analytics/pages?page_id={p_rl}", headers=ws["headers"])
    r_rl2 = client.get(f"/api/v1/analytics/pages?page_id={p_rl}", headers=ws["headers"])
    assert r_rl1.json()["pages"][0]["status"] == "rate_limited_or_temporary"
    assert r_rl1.json()["cache"]["hit"] is False
    assert r_rl2.json()["cache"]["hit"] is False
    assert rl_calls["n"] == 2


def test_ttl_cache_workspace_isolation_and_refresh_bypass(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    calls = _install_standard_mocks(monkeypatch)
    ws_a = meta_analytics_env["create_user"](role="customer_admin", email="ca@shop.test", ws_name="Cache A")
    ws_b = meta_analytics_env["create_user"](role="customer_admin", email="cb@shop.test", ws_name="Cache B")
    meta_analytics_env["add_page"](workspace_id=ws_a["workspace_id"], fb_page_id="fb_a1", name="Page A")
    meta_analytics_env["add_page"](workspace_id=ws_b["workspace_id"], fb_page_id="fb_b1", name="Page B")

    r1 = client.get("/api/v1/analytics/pages?range=7d", headers=ws_a["headers"])
    assert r1.status_code == 200
    assert r1.json()["cache"]["hit"] is False
    profile_calls_after_first = calls["profile"]

    # Second call for WS A -> cache hit (no extra Meta API calls)
    r2 = client.get("/api/v1/analytics/pages?range=7d", headers=ws_a["headers"])
    assert r2.status_code == 200
    assert r2.json()["cache"]["hit"] is True
    assert calls["profile"] == profile_calls_after_first

    # WS B does NOT hit WS A's cache!
    r_b = client.get("/api/v1/analytics/pages?range=7d", headers=ws_b["headers"])
    assert r_b.status_code == 200
    assert r_b.json()["cache"]["hit"] is False
    assert r_b.json()["pages"][0]["fb_page_id"] == "fb_b1"
    assert calls["profile"] == profile_calls_after_first + 1

    # refresh=true bypasses cache
    r3 = client.get("/api/v1/analytics/pages?range=7d&refresh=true", headers=ws_a["headers"])
    assert r3.status_code == 200
    assert r3.json()["cache"]["hit"] is False
    assert calls["profile"] == profile_calls_after_first + 2


def test_csv_exports_scopes_formula_safety_and_unavailable_na(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    _install_standard_mocks(monkeypatch)
    ws = meta_analytics_env["create_user"](role="customer_admin", email="exp@shop.test", ws_name="Exp Shop")
    meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_a1", name="=Shop A")

    # Existing default scope=workspace preserved
    r_ws = client.get("/api/v1/analytics/export?format=csv&range=7d", headers=ws["headers"])
    assert r_ws.status_code == 200
    assert "MJ Management — Workspace Analytics Report" in r_ws.text

    # scope=pages with formula safety
    r_pages = client.get("/api/v1/analytics/export?format=csv&scope=pages&range=7d", headers=ws["headers"])
    assert r_pages.status_code == 200
    assert "FACEBOOK PAGE OVERVIEW ANALYTICS" in r_pages.text
    assert "'=Shop A Flagship" in r_pages.text
    assert "DATE-RANGE COMPARISON" in r_pages.text
    assert "EAAB_SECRET_PAGE_TOKEN_XYZ" not in r_pages.text

    # scope=posts with formula neutralization and N/A for missing metrics (NEVER 0)
    r_posts = client.get("/api/v1/analytics/export?format=csv&scope=posts&range=7d", headers=ws["headers"])
    assert r_posts.status_code == 200
    assert "POST PERFORMANCE SUMMARY" in r_posts.text
    assert "BEST & WORST PERFORMING POSTS" in r_posts.text
    assert "'=Flash Sale Launch!" in r_posts.text
    # Row for p_missing_insights must show N/A (not 0) for reach, impressions, shares, total_engagement, engagement_rate
    miss_line = next(line for line in r_posts.text.splitlines() if line.startswith("p_missing_insights,"))
    assert ",N/A,N/A,10,2,N/A,N/A,N/A," in miss_line

    # scope=full combines workspace + pages + posts + rankings
    r_full = client.get("/api/v1/analytics/export?format=csv&scope=full&range=7d", headers=ws["headers"])
    assert r_full.status_code == 200
    assert "Workspace Analytics Report" in r_full.text
    assert "FACEBOOK PAGE OVERVIEW ANALYTICS" in r_full.text
    assert "POST PERFORMANCE SUMMARY" in r_full.text
    assert "BEST & WORST PERFORMING POSTS" in r_full.text

    # Invalid scope -> 400; PDF -> 501
    assert client.get("/api/v1/analytics/export?format=csv&scope=invalid", headers=ws["headers"]).status_code == 400
    assert client.get("/api/v1/analytics/export?format=pdf&scope=full", headers=ws["headers"]).status_code == 501


def test_date_ranges_custom_and_previous_period_bounds(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    _install_standard_mocks(monkeypatch)
    ws = meta_analytics_env["create_user"](role="customer_admin", email="d@shop.test", ws_name="Date Shop")
    meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_a1", name="Shop A")

    # 30d and 90d return exact span lengths
    r_30 = client.get("/api/v1/analytics/pages?range=30d", headers=ws["headers"])
    assert r_30.status_code == 200
    assert len(r_30.json()["daily_trends"]) == 30

    r_90 = client.get("/api/v1/analytics/pages?range=90d", headers=ws["headers"])
    assert r_90.status_code == 200
    assert len(r_90.json()["daily_trends"]) == 90

    # Custom 5-day range sets equal-length previous 5-day window immediately prior
    r_custom = client.get(
        "/api/v1/analytics/pages?range=custom&date_from=2026-12-10&date_to=2026-12-14",
        headers=ws["headers"],
    )
    assert r_custom.status_code == 200
    p = r_custom.json()["period"]
    assert p["start_date"] == "2026-12-10"
    assert p["end_date"] == "2026-12-14"
    assert p["prev_start_date"] == "2026-12-05"
    assert p["prev_end_date"] == "2026-12-09"
    assert len(r_custom.json()["daily_trends"]) == 5

    # Invalid custom range -> 400
    assert (
        client.get(
            "/api/v1/analytics/pages?range=custom&date_from=2026-12-15&date_to=2026-12-10",
            headers=ws["headers"],
        ).status_code
        == 400
    )


def test_oauth_requests_optional_read_insights_without_changing_required_scopes(monkeypatch):
    from urllib.parse import parse_qs, urlparse
    from app.core.config import get_settings
    from app.integrations import meta_graph as mg

    settings = get_settings()
    monkeypatch.setattr(settings, "meta_app_id", "123456")
    monkeypatch.setattr(settings, "meta_app_secret", "fake-secret")
    monkeypatch.setattr(settings, "meta_redirect_uri", "https://example.com/callback")

    assert "read_insights" not in mg.REQUIRED_META_PERMISSIONS
    assert "read_insights" not in mg.POST_PUBLISH_META_PERMISSIONS
    assert "read_insights" in mg.INSIGHTS_META_PERMISSIONS

    oauth_url = mg.build_meta_oauth_url("state-xyz")
    scopes = set(parse_qs(urlparse(oauth_url).query)["scope"][0].split(","))
    assert "read_insights" in scopes
    assert set(mg.REQUIRED_META_PERMISSIONS.keys()).issubset(scopes)
    assert set(mg.POST_PUBLISH_META_PERMISSIONS.keys()).issubset(scopes)


def test_fetch_page_insights_chunking_dedup_and_partial_failure(monkeypatch):
    from datetime import date, timedelta
    from app.integrations import meta_graph as mg

    # 1. Exact boundary windows
    assert mg._split_insights_date_windows(date(2026, 1, 1), date(2026, 1, 8)) == [
        (date(2026, 1, 1), date(2026, 1, 8))
    ]
    assert len(mg._split_insights_date_windows(date(2026, 1, 1), date(2026, 4, 1))) == 1  # 90 days
    w_200 = mg._split_insights_date_windows(date(2026, 1, 1), date(2026, 7, 20))  # 200 days
    assert len(w_200) == 3
    assert w_200[0] == (date(2026, 1, 1), date(2026, 4, 1))
    assert w_200[1] == (date(2026, 4, 1), date(2026, 6, 30))
    assert w_200[2] == (date(2026, 6, 30), date(2026, 7, 20))

    # 2. Overlapping boundary date deduplicated & chronological
    seen_calls = []

    def fake_probe(_target, _tok, metrics, params, **_kw):
        seen_calls.append((params["since"], params["until"]))
        if params["since"] == "2026-01-01":
            return {
                "metrics": {
                    "page_total_media_view_unique": [
                        {"date": "2026-01-02", "end_time": "2026-01-03T08:00:00+0000", "value": 20},
                        {"date": "2026-04-01", "end_time": "2026-04-02T08:00:00+0000", "value": 50},
                    ]
                },
                "unavailable_reasons": {},
                "error": None,
            }
        if params["since"] == "2026-04-01":
            return {
                "metrics": {
                    "page_total_media_view_unique": [
                        # Duplicate boundary date must NOT double-count
                        {"date": "2026-04-01", "end_time": "2026-04-02T08:00:00+0000", "value": 999},
                        {"date": "2026-04-02", "end_time": "2026-04-03T08:00:00+0000", "value": 30},
                    ]
                },
                "unavailable_reasons": {},
                "error": None,
            }
        # Third window fails transiently -> partial failure honestly preserved
        raise MetaGraphError("Rate limited on chunk 3", code=17, category="temporary_error")

    monkeypatch.setattr(mg, "_fetch_insights_with_probe", fake_probe)
    res = mg.fetch_page_insights(
        "fb_chunk_page",
        "fake_tok",
        since_date=date(2026, 1, 1),
        until_date=date(2026, 7, 20),
        metrics=["page_total_media_view_unique"],
    )
    assert len(seen_calls) == 3
    pts = res["metrics"]["page_total_media_view_unique"]
    assert [(p["date"], p["value"]) for p in pts] == [
        ("2026-01-02", 20),
        ("2026-04-01", 50),
        ("2026-04-02", 30),
    ]
    assert res["error"]["partial_failure"] is True
    assert res["error"]["category"] == "temporary_error"
    assert res["error"]["failed_windows"] == ["2026-06-30..2026-07-20"]
    assert "not treated as 0" in res["unavailable_reasons"]["page_total_media_view_unique"].lower()

    # 3. Single-window non-permission error dict keeps exact category
    def fake_single_error(*_a, **_kw):
        return {
            "metrics": {"page_total_media_view_unique": None},
            "unavailable_reasons": {"page_total_media_view_unique": "Rate limit"},
            "error": {"category": "temporary_error", "code": 17, "subcode": None, "message": "Rate limit hit"},
        }

    monkeypatch.setattr(mg, "_fetch_insights_with_probe", fake_single_error)
    res_single = mg.fetch_page_insights(
        "fb_1",
        "fake_tok",
        since_date=date(2026, 12, 1),
        until_date=date(2026, 12, 8),
        metrics=["page_total_media_view_unique"],
    )
    assert res_single["error"]["category"] == "temporary_error"


def test_error_category_preservation_and_daily_accumulated_label(meta_analytics_env, monkeypatch):
    client = meta_analytics_env["client"]
    ws = meta_analytics_env["create_user"](role="customer_admin", email="cat@shop.test", ws_name="Cat Shop")
    p_rl = meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_cat_rl", name="RL Page")
    p_blk = meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_cat_blk", name="Block Page")
    p_part = meta_analytics_env["add_page"](workspace_id=ws["workspace_id"], fb_page_id="fb_cat_part", name="Part Page")

    monkeypatch.setattr(
        "app.services.meta_insights_service.fetch_page_profile_metrics",
        lambda fb_id, _t: {
            "fb_page_id": fb_id,
            "name": fb_id,
            "followers_count": 250,
            "fan_count": 240,
            "link": None,
            "picture_url": None,
        },
    )
    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_published_posts", lambda *_a, **_kw: [])

    def fake_page_insights(fb_id, _t, **_kw):
        if fb_id == "fb_cat_rl":
            return {
                "metrics": {},
                "unavailable_reasons": {},
                "error": {"category": "temporary_error", "code": 17, "message": "Meta rate limit"},
            }
        if fb_id == "fb_cat_blk":
            return {
                "metrics": {},
                "unavailable_reasons": {},
                "error": {"category": "app_access_blocked", "code": 200, "subcode": 5258005, "message": "App blocked"},
            }
        return {
            "metrics": {
                "page_total_media_view_unique": [{"date": "2026-12-10", "end_time": "2026-12-11T08:00:00+0000", "value": 42}],
            },
            "unavailable_reasons": {
                "page_total_media_view_unique": "Partial insights data: failed for window(s) 2026-12-11..2026-12-15. Missing days are omitted, not treated as 0.",
            },
            "error": {"category": "temporary_error", "partial_failure": True, "message": "Transient error"},
        }

    monkeypatch.setattr("app.services.meta_insights_service.fetch_page_insights", fake_page_insights)

    r_rl = client.get(f"/api/v1/analytics/pages?page_id={p_rl}&range=7d", headers=ws["headers"])
    assert r_rl.status_code == 200
    assert r_rl.json()["pages"][0]["status"] == "rate_limited_or_temporary"  # NOT permission_missing!
    assert r_rl.json()["cache"]["hit"] is False

    r_blk = client.get(f"/api/v1/analytics/pages?page_id={p_blk}&range=7d", headers=ws["headers"])
    assert r_blk.status_code == 200
    assert r_blk.json()["pages"][0]["status"] == "app_access_blocked"  # NOT permission_missing!

    r_part = client.get(
        f"/api/v1/analytics/pages?page_id={p_part}&range=custom&date_from=2026-12-10&date_to=2026-12-14",
        headers=ws["headers"],
    )
    assert r_part.status_code == 200
    assert r_part.json()["pages"][0]["status"] == "partial"
    assert r_part.json()["pages"][0]["metrics"]["reach"] == 42
    assert "omitted" in r_part.json()["pages"][0]["unavailable_reasons"]["reach"].lower()

    # Metric metadata & CSV export explicitly label Daily Accumulated Unique Viewers
    meta_reach = next(
        m for m in r_part.json()["metric_availability"]["supported_page_metrics"] if m["field"] == "reach"
    )
    assert "daily accumulated unique viewers" in meta_reach["note"].lower()

    r_csv = client.get(
        f"/api/v1/analytics/export?format=csv&scope=pages&page_id={p_part}&range=custom&date_from=2026-12-10&date_to=2026-12-14",
        headers=ws["headers"],
    )
    assert r_csv.status_code == 200
    assert "Daily Accumulated Unique Viewers" in r_csv.text

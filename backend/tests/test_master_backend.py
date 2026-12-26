from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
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
from app.core.encryption import encrypt_token
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import (
    AdminAuditLog,
    Comment,
    FacebookPage,
    MessengerConversation,
    ScheduledPost,
    SubscriptionEvent,
    SubscriptionPlan,
    UsageRecord,
    User,
    Workspace,
    WorkspaceSubscription,
)
from app.services.billing_seed import seed_billing_defaults
from app.services.comment_automation_service import (
    COMMENT_REQUIRED_PERMISSIONS,
    _send_reply_for_comment,
)
from app.services.messenger_automation_service import (
    MESSENGER_REQUIRED_PERMISSIONS,
    _send_outgoing_message,
)
from app.services.subscription_service import add_one_calendar_month
from app.services.usage_service import (
    SubscriptionLimitExceededError,
    current_business_date,
    enforce_usage_limit,
    increment_usage,
)


@pytest.fixture()
def master_env(monkeypatch):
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
            headers={"kid": "master-backend-key"},
        )

    def seed_admin():
        admin_sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            ws = Workspace(name="MJ Admin HQ", slug=f"adm-{uuid.uuid4().hex[:6]}", status="active")
            db.add(ws)
            db.flush()
            u = User(
                workspace_id=ws.id,
                supabase_user_id=admin_sub,
                email="master-admin@mj.example",
                full_name="Master Owner",
                role="super_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            db.commit()
            return u.id, {
                "Authorization": f"Bearer {make_token(str(admin_sub), 'master-admin@mj.example')}"
            }

    yield TestingSessionLocal, make_token, seed_admin

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_structured_limit_error_codes_and_usage_endpoint(master_env):
    SessionLocal, make_token, _seed_admin = master_env
    client = TestClient(app)

    headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'codes@mj.example')}"}
    me = client.get("/api/v1/auth/me", headers=headers).json()
    ws_id = uuid.UUID(me["workspace"]["id"])

    # Verify GET /api/v1/billing/usage schema
    usage_res = client.get("/api/v1/billing/usage", headers=headers)
    assert usage_res.status_code == 200
    body = usage_res.json()
    assert body["timezone"] == "Asia/Dhaka"
    assert "usage_date" in body
    assert body["reset_at"].endswith("+06:00")
    assert body["plan"]["slug"] == "free"
    by_metric = {m["metric"]: m for m in body["metrics"]}
    for key in (
        "comments",
        "messenger",
        "pages",
        "team_members",
        "automation_rules",
        "scheduled_posts",
    ):
        assert key in by_metric
        assert set(by_metric[key].keys()) == {
            "metric",
            "label",
            "period",
            "used",
            "limit",
            "remaining",
            "unlimited",
            "not_included",
            "reset_at",
        }
    assert by_metric["comments"]["reset_at"].endswith("+06:00")
    assert by_metric["scheduled_posts"]["reset_at"].endswith("+06:00")
    assert by_metric["pages"]["reset_at"] is None
    assert by_metric["team_members"]["reset_at"] is None

    # Verify every single exact error code + HTTP status + reset_at behavior
    with SessionLocal() as db:
        expected = [
            ("comments", 100, "DAILY_COMMENT_LIMIT_REACHED", 429, True),
            ("messenger", 50, "DAILY_MESSENGER_LIMIT_REACHED", 429, True),
            ("scheduled_posts", 10, "MONTHLY_POST_LIMIT_REACHED", 429, True),
            ("pages", 1, "PAGE_LIMIT_REACHED", 403, False),
            ("team_members", 1, "TEAM_MEMBER_LIMIT_REACHED", 403, False),
            ("automation_rules", 2, "AUTOMATION_LIMIT_REACHED", 403, False),
        ]
        for metric, limit, code, status_code, has_reset in expected:
            err = SubscriptionLimitExceededError(
                metric=metric,
                used=limit,
                limit=limit,
                plan_name="Free",
                reset_at="2026-12-27T00:00:00+06:00" if has_reset else None,
            )
            payload = err.to_payload()
            assert err.http_status == status_code
            assert payload["error"] == code
            assert payload["metric"] == metric
            assert payload["used"] == limit
            assert payload["limit"] == limit
            assert payload["remaining"] == 0
            assert payload["plan"] == "Free"
            assert payload["upgrade_required"] is True
            assert (payload["reset_at"] is not None) == has_reset
            assert payload["detail"]

        # limit == 0 ALWAYS returns FEATURE_NOT_INCLUDED with 403
        zero_err = SubscriptionLimitExceededError(
            metric="scheduled_posts",
            used=0,
            limit=0,
            plan_name="Basic",
            reset_at="2027-01-01T00:00:00+06:00",
        )
        assert zero_err.http_status == 403
        assert zero_err.to_payload()["error"] == "FEATURE_NOT_INCLUDED"

        # Over-limit comment/messenger automation records exact error code and skips Meta
        page = FacebookPage(
            workspace_id=ws_id,
            fb_page_id="777888999",
            name="Quota Page",
            is_connected=True,
            connection_status="connected",
            automation_enabled=True,
            messenger_automation_enabled=True,
            token_is_valid=True,
            encrypted_page_access_token=encrypt_token("tok"),
            webhook_subscribed=True,
            webhook_subscribed_fields=json.dumps(["feed", "messages"]),
            granted_permissions=json.dumps(
                COMMENT_REQUIRED_PERMISSIONS + MESSENGER_REQUIRED_PERMISSIONS
            ),
        )
        db.add(page)
        db.flush()
        increment_usage(db, ws_id, "comments", amount=100, commit=True)
        increment_usage(db, ws_id, "messenger", amount=50, commit=True)

        c = Comment(
            workspace_id=ws_id,
            facebook_page_id=page.id,
            fb_comment_id="c_over_limit",
            customer_name="Rafiq",
            comment_text="price?",
            reply_status="pending",
            reply_mode="auto",
        )
        conv = MessengerConversation(
            workspace_id=ws_id,
            facebook_page_id=page.id,
            fb_thread_id="t_over_limit",
            psid="psid_over",
            customer_name="Salma",
            status="waiting",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add_all([c, conv])
        db.commit()

        _send_reply_for_comment(db, page, c, "100 BDT", mode="auto")
        _send_outgoing_message(db, page, conv, "hello", original_text="hi", mode="auto")
        assert "DAILY_COMMENT_LIMIT_REACHED" in (c.error_message or "")
        msg = db.scalars(
            select(MessengerConversation).where(MessengerConversation.id == conv.id)
        ).first()
        assert msg is not None
        today = current_business_date()
        # Did NOT increment past limit
        assert (
            db.scalar(
                select(UsageRecord.quantity).where(
                    UsageRecord.workspace_id == ws_id,
                    UsageRecord.metric == "comments",
                    UsageRecord.usage_date == today,
                )
            )
            == 100
        )


def test_scheduled_posts_crud_atomic_quota_and_isolation(master_env):
    SessionLocal, make_token, _seed_admin = master_env
    client = TestClient(app)

    headers_a = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'posts_a@mj.example')}"}
    headers_b = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'posts_b@mj.example')}"}
    me_a = client.get("/api/v1/auth/me", headers=headers_a).json()
    me_b = client.get("/api/v1/auth/me", headers=headers_b).json()
    ws_a = uuid.UUID(me_a["workspace"]["id"])
    ws_b = uuid.UUID(me_b["workspace"]["id"])

    with SessionLocal() as db:
        page_a = FacebookPage(
            workspace_id=ws_a,
            fb_page_id="page_a_sched",
            name="Shop A Page",
            is_connected=True,
            connection_status="connected",
        )
        db.add(page_a)
        db.commit()
        page_a_id = str(page_a.id)

    sched_time = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    # Reject javascript: media_url
    bad = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Bad",
            "content": "Nope",
            "media_url": "javascript:alert(1)",
            "scheduled_for": sched_time,
        },
        headers=headers_a,
    )
    assert bad.status_code == 400

    # Workspace B cannot attach Workspace A's Facebook page
    cross_page = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Hack",
            "content": "Cross ws page",
            "facebook_page_id": page_a_id,
            "scheduled_for": sched_time,
        },
        headers=headers_b,
    )
    assert cross_page.status_code == 403

    # Create 10 scheduled posts on Free plan (exact monthly limit)
    created_ids = []
    for i in range(10):
        res = client.post(
            "/api/v1/scheduled-posts",
            json={
                "title": f"Post {i + 1}",
                "content": f"Launch promo #{i + 1}",
                "facebook_page_id": page_a_id,
                "scheduled_for": sched_time,
                "media_url": "https://cdn.example.com/banner.png" if i == 0 else None,
            },
            headers=headers_a,
        )
        assert res.status_code == 201
        created_ids.append(res.json()["id"])

    # 11th post MUST fail atomically with 429 MONTHLY_POST_LIMIT_REACHED
    blocked = client.post(
        "/api/v1/scheduled-posts",
        json={
            "title": "Post 11",
            "content": "Should fail",
            "scheduled_for": sched_time,
        },
        headers=headers_a,
    )
    assert blocked.status_code == 429
    detail = blocked.json()["detail"]
    assert detail["error"] == "MONTHLY_POST_LIMIT_REACHED"
    assert detail["metric"] == "scheduled_posts"
    assert detail["used"] == 10
    assert detail["limit"] == 10
    assert detail["remaining"] == 0
    assert detail["upgrade_required"] is True
    assert detail["reset_at"].endswith("+06:00")

    # Confirm DB has exactly 10 rows and UsageRecord sum == 10
    with SessionLocal() as db:
        count = len(
            db.scalars(select(ScheduledPost).where(ScheduledPost.workspace_id == ws_a)).all()
        )
        assert count == 10
        qty = db.scalar(
            select(UsageRecord.quantity).where(
                UsageRecord.workspace_id == ws_a,
                UsageRecord.metric == "scheduled_posts",
            )
        )
        assert qty == 10

    # Workspace B cannot list, read, edit, or delete Workspace A's posts
    assert client.get("/api/v1/scheduled-posts", headers=headers_b).json()["total"] == 0
    assert client.get(f"/api/v1/scheduled-posts/{created_ids[0]}", headers=headers_b).status_code == 404
    assert (
        client.patch(
            f"/api/v1/scheduled-posts/{created_ids[0]}",
            json={"title": "Hacked"},
            headers=headers_b,
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/scheduled-posts/{created_ids[0]}", headers=headers_b).status_code == 404

    # Workspace A CAN edit and delete even while AT the monthly limit!
    patched = client.patch(
        f"/api/v1/scheduled-posts/{created_ids[0]}",
        json={"title": "Updated Post 1", "status": "draft"},
        headers=headers_a,
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Updated Post 1"
    assert patched.json()["status"] == "draft"

    deleted = client.delete(f"/api/v1/scheduled-posts/{created_ids[0]}", headers=headers_a)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    # Ensure ws_b is untouched
    with SessionLocal() as db:
        assert not db.scalars(select(ScheduledPost).where(ScheduledPost.workspace_id == ws_b)).all()


def test_admin_subscription_manage_actions_snapshots_and_overview(master_env):
    SessionLocal, make_token, seed_admin = master_env
    client = TestClient(app)
    _admin_id, admin_headers = seed_admin()

    cust_headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'ops@mj.example')}"}
    me = client.get("/api/v1/auth/me", headers=cust_headers).json()
    ws_id = uuid.UUID(me["workspace"]["id"])

    # Customer MUST be denied from manage endpoint
    assert (
        client.post(
            "/api/v1/admin/billing/subscriptions/manage",
            json={
                "workspace_id": str(ws_id),
                "action": "assign_plan",
                "reason": "Self upgrade attempt",
            },
            headers=cust_headers,
        ).status_code
        == 403
    )

    with SessionLocal() as db:
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        ultra = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "ultra"))
        biz = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "business"))
        pro_id, ultra_id, biz_id = str(pro.id), str(ultra.id), str(biz.id)

        # Put workspace at 80% of Free comments limit (80/100) so approaching_limits picks it up!
        increment_usage(db, ws_id, "comments", amount=80, commit=True)
        increment_usage(db, ws_id, "messenger", amount=12, commit=True)
        increment_usage(db, ws_id, "scheduled_posts", amount=3, commit=True)

    # Overview reflects team_members_total and customers_approaching_limits (>=80%)
    ov1 = client.get("/api/v1/admin/billing/business-overview", headers=admin_headers).json()
    assert ov1["usage"]["team_members_total"] >= 1
    assert ov1["overview"]["suspended_subscriptions"] == 0
    approaching = ov1["operations"]["customers_approaching_limits"]
    assert any(
        a["workspace_id"] == str(ws_id) and a["metric"] == "comments" and a["percent"] == 80.0
        for a in approaching
    )

    # /customers includes full per-workspace usage snapshot
    custs = client.get(
        "/api/v1/admin/billing/customers",
        params={"search": "ops@mj"},
        headers=admin_headers,
    ).json()
    assert custs["total"] == 1
    row = custs["items"][0]
    assert row["comments_used"] == 80
    assert row["messenger_used"] == 12
    assert row["scheduled_posts_used"] == 3
    assert row["connected_pages"] == 0
    assert row["team_members"] == 1
    assert row["automation_rules"] == 0
    assert row["usage"]["comments_used"] == 80

    # Validation checks
    assert (
        client.post(
            "/api/v1/admin/billing/subscriptions/manage",
            json={
                "workspace_id": str(ws_id),
                "action": "assign_plan",
                "plan_id": str(uuid.uuid4()),
                "reason": "Unknown plan",
            },
            headers=admin_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/admin/billing/subscriptions/manage",
            json={
                "workspace_id": str(ws_id),
                "action": "bogus_action",
                "reason": "Invalid action",
            },
            headers=admin_headers,
        ).status_code
        == 400
    )

    # 1. assign_plan (Pro, 2 months)
    r_assign = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "assign_plan",
            "plan_id": pro_id,
            "duration_months": 2,
            "effective_mode": "immediate",
            "reason": "Initial enterprise onboarding",
        },
        headers=admin_headers,
    )
    assert r_assign.status_code == 200
    assert r_assign.json()["subscription"]["plan_slug"] == "pro"

    # 2. upgrade (next_cycle -> schedules pending without cancelling current active!)
    r_next = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "upgrade",
            "plan_id": ultra_id,
            "duration_months": 1,
            "effective_mode": "next_cycle",
            "reason": "Queued upgrade for next cycle",
        },
        headers=admin_headers,
    )
    assert r_next.status_code == 200
    assert r_next.json()["status"] == "scheduled"
    assert r_next.json()["subscription"]["status"] == "pending"

    # 3. downgrade (immediate -> replaces active)
    r_down = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "downgrade",
            "plan_id": pro_id,
            "effective_mode": "immediate",
            "reason": "Customer requested downgrade",
        },
        headers=admin_headers,
    )
    assert r_down.status_code == 200
    assert r_down.json()["status"] == "activated"

    # 4. activate_complimentary -> complimentary=true in SubscriptionEvent
    r_comp = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "activate_complimentary",
            "plan_id": biz_id,
            "reason": "Partner complimentary grant",
        },
        headers=admin_headers,
    )
    assert r_comp.status_code == 200
    assert r_comp.json()["subscription"]["plan_slug"] == "business"

    # 5. extend (+2 months)
    r_ext = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "extend",
            "duration_months": 2,
            "reason": "Loyalty extension",
        },
        headers=admin_headers,
    )
    assert r_ext.status_code == 200
    assert r_ext.json()["status"] == "extended"

    # 6. custom_expiry
    custom_end = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
    r_cust = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "custom_expiry",
            "custom_expires_at": custom_end,
            "reason": "Aligned to contract end date",
        },
        headers=admin_headers,
    )
    assert r_cust.status_code == 200
    assert r_cust.json()["status"] == "updated"

    # 7. suspend -> increments overview.suspended_subscriptions
    r_susp = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "suspend",
            "reason": "Compliance review hold",
        },
        headers=admin_headers,
    )
    assert r_susp.status_code == 200
    assert r_susp.json()["status"] == "suspended"

    ov2 = client.get("/api/v1/admin/billing/business-overview", headers=admin_headers).json()
    assert ov2["overview"]["suspended_subscriptions"] == 1

    # 8. reactivate -> clears suspended count
    r_react = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "reactivate",
            "reason": "Compliance cleared",
        },
        headers=admin_headers,
    )
    assert r_react.status_code == 200
    assert r_react.json()["status"] == "reactivated"

    ov3 = client.get("/api/v1/admin/billing/business-overview", headers=admin_headers).json()
    assert ov3["overview"]["suspended_subscriptions"] == 0

    # 9. cancel
    r_cancel = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "cancel",
            "reason": "Customer churned",
        },
        headers=admin_headers,
    )
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "cancelled"

    # /subscriptions includes usage snapshot + full history preserved
    subs = client.get("/api/v1/admin/billing/subscriptions", headers=admin_headers).json()
    assert subs["total"] >= 5
    assert subs["items"][0]["comments_used"] == 80
    assert subs["items"][0]["usage"]["scheduled_posts_used"] == 3

    # Verify BOTH AdminAuditLog and SubscriptionEvent recorded (complimentary=True!)
    with SessionLocal() as db:
        comp_events = list(
            db.scalars(
                select(SubscriptionEvent).where(
                    SubscriptionEvent.workspace_id == ws_id,
                    SubscriptionEvent.event_type == "admin_complimentary_activation",
                )
            ).all()
        )
        assert len(comp_events) == 1
        assert comp_events[0].event_metadata.get("complimentary") is True

        audit_actions = set(
            db.scalars(select(AdminAuditLog.action_type)).all()
        )
        for expected_audit in (
            "admin_assign_plan_subscription",
            "admin_upgrade_subscription",
            "admin_downgrade_subscription",
            "admin_complimentary_subscription",
            "admin_extend_subscription",
            "admin_custom_expiry_subscription",
            "admin_suspend_subscription",
            "admin_reactivate_subscription",
            "admin_cancel_subscription",
        ):
            assert expected_audit in audit_actions

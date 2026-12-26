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
from app.integrations.meta_graph import MetaGraphError
from app.main import app
from app.models import (
    AdminAuditLog,
    BillingPayment,
    Comment,
    CommentReplyRule,
    FacebookPage,
    MessengerConversation,
    MessengerMessage,
    MessengerReplyRule,
    ReplySetting,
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
    check_usage_limit,
    current_business_date,
    enforce_usage_limit,
    increment_usage,
)


@pytest.fixture()
def step56_env(monkeypatch):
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
    monkeypatch.setattr(settings, "meta_token_encryption_key", Fernet.generate_key().decode("utf-8"))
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
            headers={"kid": "step56-key"},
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
                email="boss@mj.example",
                full_name="Platform Owner",
                role="super_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            db.commit()
            return u.id, {"Authorization": f"Bearer {make_token(str(admin_sub), 'boss@mj.example')}"}

    yield TestingSessionLocal, make_token, seed_admin

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def _create_page(db: Session, ws_id: uuid.UUID, fb_page_id: str) -> FacebookPage:
    p = FacebookPage(
        workspace_id=ws_id,
        fb_page_id=fb_page_id,
        name=f"Page {fb_page_id}",
        is_connected=True,
        connection_status="connected",
        automation_enabled=True,
        messenger_automation_enabled=True,
        token_is_valid=True,
        encrypted_page_access_token=encrypt_token("fake-tok"),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed", "messages"]),
        granted_permissions=json.dumps(COMMENT_REQUIRED_PERMISSIONS + MESSENGER_REQUIRED_PERMISSIONS),
    )
    db.add(p)
    db.flush()
    return p


def test_usage_limits_zero_exact_unlimited_expired_and_isolation(step56_env):
    SessionLocal, _make_token, _seed_admin = step56_env
    with SessionLocal() as db:
        ws_a = Workspace(name="WS A", slug="ws-a", status="active")
        ws_b = Workspace(name="WS B", slug="ws-b", status="active")
        db.add_all([ws_a, ws_b])
        db.flush()

        ultra = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "ultra"))
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        custom_zero = SubscriptionPlan(
            slug="zero-test",
            name="Zero Test",
            monthly_price=Decimal("0.00"),
            limits={"comments_per_day": 0, "messenger_per_day": 0, "pages": 0, "team_members": 0, "automation_rules": 0, "scheduled_posts_per_month": 0},
        )
        db.add(custom_zero)
        db.flush()

        # Expired paid subscription MUST fall back to Free limits
        db.add(
            WorkspaceSubscription(
                workspace_id=ws_a.id,
                plan_id=pro.id,
                status="active",
                billing_cycle="monthly",
                starts_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                expires_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            )
        )
        # Active Ultra plan on WS B has unlimited scheduled posts (-1)
        now = datetime.now(timezone.utc)
        db.add(
            WorkspaceSubscription(
                workspace_id=ws_b.id,
                plan_id=ultra.id,
                status="active",
                billing_cycle="monthly",
                starts_at=now,
                expires_at=add_one_calendar_month(now),
            )
        )
        db.commit()

        # WS A fell back to Free (100 comments/day)
        increment_usage(db, ws_a.id, "comments", amount=99, commit=True)
        assert check_usage_limit(db, ws_a.id, "comments").allowed is True
        increment_usage(db, ws_a.id, "comments", amount=1, commit=True)
        with pytest.raises(SubscriptionLimitExceededError) as exc_info:
            enforce_usage_limit(db, ws_a.id, "comments")
        payload = exc_info.value.to_payload()
        assert payload["error"] == "DAILY_COMMENT_LIMIT_REACHED"
        assert payload["metric"] == "comments"
        assert payload["used"] == 100
        assert payload["limit"] == 100
        assert payload["remaining"] == 0
        assert payload["plan"] == "Free"
        assert payload["reset_at"] is not None
        assert payload["upgrade_required"] is True
        assert exc_info.value.http_status == 429

        # WS B is completely isolated and has Ultra (3000 comments/day + unlimited scheduled_posts)
        assert check_usage_limit(db, ws_b.id, "comments").allowed is True
        sched = check_usage_limit(db, ws_b.id, "scheduled_posts")
        assert sched.limit == -1
        assert sched.allowed is True
        assert sched.remaining is None

        # Pending/rejected payments do NOT grant paid limits
        db.add(
            BillingPayment(
                workspace_id=ws_a.id,
                plan_id=ultra.id,
                payment_method="bkash",
                transaction_id="PEND-NO-LIMIT",
                amount=Decimal("1499.00"),
                status="pending",
            )
        )
        db.commit()
        assert check_usage_limit(db, ws_a.id, "comments").plan_slug == "free"

        # Zero limit strictly blocks usage
        ws_z = Workspace(name="WS Z", slug="ws-z", status="active")
        db.add(ws_z)
        db.flush()
        db.add(
            WorkspaceSubscription(
                workspace_id=ws_z.id,
                plan_id=custom_zero.id,
                status="active",
                billing_cycle="monthly",
                starts_at=now,
                expires_at=add_one_calendar_month(now),
            )
        )
        db.commit()
        with pytest.raises(SubscriptionLimitExceededError) as z_exc:
            enforce_usage_limit(db, ws_z.id, "pages")
        assert z_exc.value.http_status == 403
        assert z_exc.value.limit == 0
        assert z_exc.value.to_payload()["error"] == "FEATURE_NOT_INCLUDED"


def test_failed_replies_do_not_consume_quota_and_automation_rules_enforced(step56_env, monkeypatch):
    SessionLocal, make_token, _seed_admin = step56_env
    client = TestClient(app)

    headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'quota@mj.example')}"}
    me = client.get("/api/v1/auth/me", headers=headers).json()
    ws_id = uuid.UUID(me["workspace"]["id"])

    # Free plan allows 2 automation rules total (comment + messenger)
    r1 = client.post(
        "/api/v1/settings/rules",
        json={"name": "R1", "keyword": "price", "reply_text": "100"},
        headers=headers,
    )
    assert r1.status_code == 201
    r2 = client.post(
        "/api/v1/messenger/rules",
        json={"name": "R2", "keyword": "hi", "reply_text": "hello"},
        headers=headers,
    )
    assert r2.status_code == 201
    # 3rd rule blocked with structured 403
    r3 = client.post(
        "/api/v1/settings/rules",
        json={"name": "R3", "keyword": "size", "reply_text": "M/L"},
        headers=headers,
    )
    assert r3.status_code == 403
    assert r3.json()["detail"]["error"] == "AUTOMATION_LIMIT_REACHED"
    assert r3.json()["detail"]["metric"] == "automation_rules"

    # Editing existing rule still allowed!
    assert (
        client.patch(
            f"/api/v1/settings/rules/{r1.json()['id']}",
            json={"reply_text": "200"},
            headers=headers,
        ).status_code
        == 200
    )

    # Failed comment & messenger Meta sends must NOT consume daily quota
    monkeypatch.setattr(
        "app.services.comment_automation_service.reply_to_comment",
        lambda *_a, **_kw: (_ for _ in ()).throw(MetaGraphError("Temp err", category="temporary_error")),
    )
    monkeypatch.setattr(
        "app.services.messenger_automation_service.send_messenger_message",
        lambda *_a, **_kw: (_ for _ in ()).throw(MetaGraphError("Temp err", category="temporary_error")),
    )

    with SessionLocal() as db:
        page = _create_page(db, ws_id, "555666777")
        c = Comment(
            workspace_id=ws_id,
            facebook_page_id=page.id,
            fb_comment_id="c_fail_quota",
            customer_name="Ali",
            comment_text="price?",
            reply_status="pending",
            reply_mode="auto",
        )
        conv = MessengerConversation(
            workspace_id=ws_id,
            facebook_page_id=page.id,
            fb_thread_id="t_fail_quota",
            psid="psid_fail",
            customer_name="Bob",
            status="waiting",
            last_customer_message_at=datetime.now(timezone.utc),
        )
        db.add_all([c, conv])
        db.commit()

        _send_reply_for_comment(db, page, c, "hi", mode="auto")
        _send_outgoing_message(db, page, conv, "hi", original_text="hello", mode="auto")

        today = current_business_date()
        assert db.scalar(
            select(UsageRecord.quantity).where(
                UsageRecord.workspace_id == ws_id,
                UsageRecord.metric == "comments",
                UsageRecord.usage_date == today,
            )
        ) in (None, 0)
        assert db.scalar(
            select(UsageRecord.quantity).where(
                UsageRecord.workspace_id == ws_id,
                UsageRecord.metric == "messenger",
                UsageRecord.usage_date == today,
            )
        ) in (None, 0)

    # Customer usage endpoint returns real counts
    usage_res = client.get("/api/v1/billing/usage", headers=headers)
    assert usage_res.status_code == 200
    metrics = {m["metric"]: m for m in usage_res.json()["metrics"]}
    assert metrics["automation_rules"]["used"] == 2
    assert metrics["automation_rules"]["limit"] == 2
    assert metrics["automation_rules"]["remaining"] == 0
    assert metrics["comments"]["used"] == 0


def test_business_overview_real_revenue_rbac_and_manual_manage(step56_env):
    SessionLocal, make_token, seed_admin = step56_env
    client = TestClient(app)
    _admin_id, admin_headers = seed_admin()

    cust_headers = {"Authorization": f"Bearer {make_token(str(uuid.uuid4()), 'biz@mj.example')}"}
    me = client.get("/api/v1/auth/me", headers=cust_headers).json()
    ws_id = uuid.UUID(me["workspace"]["id"])

    # Customer forbidden from ALL Main Admin Business Overview endpoints
    assert client.get("/api/v1/admin/billing/business-overview", headers=cust_headers).status_code == 403
    assert client.get("/api/v1/admin/billing/customers", headers=cust_headers).status_code == 403
    assert client.get("/api/v1/admin/billing/subscriptions", headers=cust_headers).status_code == 403
    assert client.get("/api/v1/admin/billing/plans", headers=cust_headers).status_code == 403

    # Seed 1 pending, 1 rejected, 1 approved payment -> ONLY approved counts as revenue!
    with SessionLocal() as db:
        pro = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "pro"))
        ultra = db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.slug == "ultra"))
        now = datetime.now(timezone.utc)
        db.add_all([
            BillingPayment(
                workspace_id=ws_id, plan_id=ultra.id, payment_method="bkash",
                transaction_id="OV-PEND-1", amount=Decimal("1499.00"), status="pending",
            ),
            BillingPayment(
                workspace_id=ws_id, plan_id=ultra.id, payment_method="nagad",
                transaction_id="OV-REJ-1", amount=Decimal("1499.00"), status="rejected",
                rejection_reason="Invalid TrxID",
            ),
            BillingPayment(
                workspace_id=ws_id, plan_id=pro.id, payment_method="bkash",
                transaction_id="OV-APP-1", amount=Decimal("799.00"), status="approved",
                reviewed_at=now,
            ),
        ])
        db.add(
            WorkspaceSubscription(
                workspace_id=ws_id, plan_id=pro.id, status="active",
                billing_cycle="monthly", starts_at=now, expires_at=add_one_calendar_month(now),
            )
        )
        db.commit()
        ultra_id = str(ultra.id)

    ov_res = client.get("/api/v1/admin/billing/business-overview", headers=admin_headers)
    assert ov_res.status_code == 200
    body = ov_res.json()
    assert body["overview"]["pro_subscribers"] == 1
    assert body["overview"]["pending_payments"] == 1
    assert body["overview"]["approved_payments"] == 1
    assert body["overview"]["rejected_payments"] == 1
    # Pending (1499) and rejected (1499) MUST NOT count as revenue!
    assert body["revenue"]["total_verified_revenue"] == 799
    assert body["revenue"]["mrr"] == 799

    # Searchable customers & subscriptions endpoints
    custs = client.get("/api/v1/admin/billing/customers", params={"search": "biz@mj"}, headers=admin_headers)
    assert custs.status_code == 200
    assert custs.json()["total"] == 1
    assert custs.json()["items"][0]["plan_slug"] == "pro"

    # Audited manual complimentary override + extend + cancel
    comp = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={
            "workspace_id": str(ws_id),
            "action": "activate_complimentary",
            "plan_id": ultra_id,
            "reason": "Launch partner complimentary upgrade",
        },
        headers=admin_headers,
    )
    assert comp.status_code == 200
    assert comp.json()["subscription"]["plan_slug"] == "ultra"

    ext = client.post(
        "/api/v1/admin/billing/subscriptions/manage",
        json={"workspace_id": str(ws_id), "action": "extend", "reason": "Goodwill +1 month"},
        headers=admin_headers,
    )
    assert ext.status_code == 200
    assert ext.json()["status"] == "extended"

    with SessionLocal() as db:
        assert db.scalars(
            select(AdminAuditLog).where(AdminAuditLog.action_type == "admin_complimentary_subscription")
        ).all()
        assert db.scalars(
            select(SubscriptionEvent).where(SubscriptionEvent.event_type == "admin_subscription_extended")
        ).all()

from datetime import datetime, timedelta, timezone
import hashlib
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import team as team_api
from app.core.config import get_settings
from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_OWNER,
    ROLE_VIEWER,
    WorkspaceRoleContext,
    get_workspace_role_context,
    has_permission,
    require_owner,
    require_permission,
    require_workspace_role,
    sanitize_permissions_for_role,
)
from app.database.base import Base
from app.database.session import get_db
from app.models.billing import SubscriptionEvent, SubscriptionPlan, WorkspaceSubscription
from app.models.team import (
    PERMISSION_KEYS,
    WorkspaceInvitation,
    WorkspaceMembership,
)
from app.models.user import User
from app.models.workspace import Workspace
from app.services.billing_seed import seed_billing_defaults
from app.services.team_service import (
    hash_invite_token,
    validate_facebook_profile_url,
    TeamValidationError,
)


@pytest.fixture()
def team_env(monkeypatch):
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

    # Build a clean test app mounting the team router plus RBAC probe endpoints
    # so this suite works identically before and after router.py registration.
    test_app = FastAPI()
    test_app.include_router(team_api.router, prefix="/api/v1")

    @test_app.get("/api/v1/probe/owner")
    def probe_owner(_ctx: WorkspaceRoleContext = Depends(require_owner)):
        return {"ok": True}

    @test_app.get("/api/v1/probe/billing")
    def probe_billing(
        _ctx: WorkspaceRoleContext = Depends(require_permission("can_manage_billing")),
    ):
        return {"ok": True}

    @test_app.get("/api/v1/probe/reply-comments")
    def probe_reply(
        _ctx: WorkspaceRoleContext = Depends(require_permission("can_reply_comments")),
    ):
        return {"ok": True}

    @test_app.get("/api/v1/probe/admin-or-owner")
    def probe_admin_or_owner(
        _ctx: WorkspaceRoleContext = Depends(require_workspace_role(ROLE_OWNER, ROLE_ADMIN)),
    ):
        return {"ok": True}

    @test_app.get("/api/v1/probe/context")
    def probe_context(ctx: WorkspaceRoleContext = Depends(get_workspace_role_context)):
        return {
            "role": ctx.role,
            "is_owner": ctx.is_owner,
            "is_implicit_owner": ctx.is_implicit_owner,
            "permissions": ctx.permissions,
        }

    test_app.dependency_overrides[get_db] = override_get_db

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    settings = get_settings()
    supabase_url = settings.supabase_url.rstrip("/") or "https://example.supabase.co"
    issuer = f"{supabase_url}/auth/v1"
    monkeypatch.setattr(settings, "supabase_url", supabase_url)

    class _FakeSigningKey:
        key = public_key

    class _FakeJWKClient:
        def get_signing_key_from_jwt(self, _token):
            return _FakeSigningKey()

    monkeypatch.setattr("app.core.security._get_jwk_client", lambda _url: _FakeJWKClient())

    def make_headers(sub: uuid.UUID, email: str, full_name: str = "Test User") -> dict[str, str]:
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": str(sub),
                "email": email,
                "user_metadata": {"full_name": full_name},
                "aud": "authenticated",
                "iss": issuer,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "team-test-key"},
        )
        return {"Authorization": f"Bearer {token}"}

    def seed_user_and_workspace(
        email: str,
        *,
        full_name: str = "Owner User",
        plan_slug: str = "free",
    ) -> tuple[uuid.UUID, uuid.UUID, dict[str, str]]:
        sub = uuid.uuid4()
        with TestingSessionLocal() as db:
            ws = Workspace(
                name=f"{full_name}'s Workspace",
                slug=f"ws-{uuid.uuid4().hex[:8]}",
                status="active",
            )
            db.add(ws)
            db.flush()
            user = User(
                workspace_id=ws.id,
                supabase_user_id=sub,
                email=email.lower(),
                full_name=full_name,
                role="customer_admin",
                status="active",
                is_active=True,
            )
            db.add(user)
            db.flush()

            if plan_slug != "free":
                plan = db.scalar(
                    select(SubscriptionPlan).where(SubscriptionPlan.slug == plan_slug)
                )
                assert plan is not None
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
            return ws.id, user.id, make_headers(sub, email, full_name)

    client = TestClient(test_app)
    yield client, TestingSessionLocal, seed_user_and_workspace, make_headers

    test_app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def test_implicit_owner_fallback_and_overview(team_env):
    client, _SessionLocal, seed_ws, _make_headers = team_env
    _ws_id, owner_id, owner_headers = seed_ws("owner@example.com", full_name="Alice Owner", plan_slug="pro")

    # Creator user with NO WorkspaceMembership row is transparently treated as OWNER.
    probe = client.get("/api/v1/probe/context", headers=owner_headers)
    assert probe.status_code == 200
    assert probe.json()["role"] == ROLE_OWNER
    assert probe.json()["is_owner"] is True
    assert probe.json()["is_implicit_owner"] is True
    assert all(probe.json()["permissions"][k] is True for k in PERMISSION_KEYS)

    overview = client.get("/api/v1/team/overview", headers=owner_headers)
    assert overview.status_code == 200
    body = overview.json()
    assert body["role"] == "OWNER"
    assert body["capacity"]["used"] == 1
    assert body["capacity"]["limit"] == 3  # Pro plan allows 3 team members
    assert body["capacity"]["remaining"] == 2
    assert body["capacity"]["unlimited"] is False
    assert body["capacity"]["plan_name"] == "Pro"
    assert body["counts"] == {"active_members": 1, "pending_invitations": 0}

    members = client.get("/api/v1/team/members", headers=owner_headers)
    assert members.status_code == 200
    items = members.json()["items"]
    assert len(items) == 1
    assert items[0]["user_id"] == str(owner_id)
    assert items[0]["role"] == "OWNER"
    assert items[0]["is_owner"] is True


def test_permission_ceilings_prevent_privilege_escalation():
    mod_perms = sanitize_permissions_for_role(
        ROLE_MODERATOR,
        {
            "can_manage_billing": True,
            "can_manage_team": True,
            "can_manage_pages": True,
            "can_manage_ai": True,
            "can_reply_comments": False,
        },
    )
    assert mod_perms["can_manage_billing"] is False
    assert mod_perms["can_manage_team"] is False
    assert mod_perms["can_manage_pages"] is False
    assert mod_perms["can_manage_ai"] is False
    assert mod_perms["can_reply_comments"] is False
    assert mod_perms["can_reply_messenger"] is True

    viewer_perms = sanitize_permissions_for_role(
        ROLE_VIEWER,
        {k: True for k in PERMISSION_KEYS},
    )
    assert viewer_perms["can_view_analytics"] is True
    for k in PERMISSION_KEYS:
        if k != "can_view_analytics":
            assert viewer_perms[k] is False

    owner_perms = sanitize_permissions_for_role(
        ROLE_OWNER,
        {k: False for k in PERMISSION_KEYS},
    )
    assert all(owner_perms[k] is True for k in PERMISSION_KEYS)
    assert has_permission(owner_perms, "can_manage_billing") is True


def test_facebook_profile_url_validation():
    assert validate_facebook_profile_url(None) is None
    assert validate_facebook_profile_url("   ") is None
    assert (
        validate_facebook_profile_url("https://www.facebook.com/example.user")
        == "https://www.facebook.com/example.user"
    )
    for bad in (
        "javascript:alert(1)",
        "https://evil.com/facebook.com/user",
        "https://user:pass@facebook.com/profile",
        "https://facebook.com/",
    ):
        with pytest.raises(TeamValidationError):
            validate_facebook_profile_url(bad)


def test_invite_token_hashed_only_and_security_guards(team_env):
    client, SessionLocal, seed_ws, _make_headers = team_env
    ws_id, _owner_id, owner_headers = seed_ws("owner@acme.com", full_name="Owner", plan_slug="pro")
    _mod_ws, _mod_id, mod_headers = seed_ws("mod@acme.com", full_name="Mod User")
    _other_ws, _other_id, other_headers = seed_ws("stranger@acme.com", full_name="Stranger")

    # Self-invite blocked
    self_resp = client.post(
        "/api/v1/team/invitations",
        json={"email": "OWNER@acme.com", "role": "MODERATOR"},
        headers=owner_headers,
    )
    assert self_resp.status_code == 400

    # Inviting as OWNER blocked
    owner_role_resp = client.post(
        "/api/v1/team/invitations",
        json={"email": "new@acme.com", "role": "OWNER"},
        headers=owner_headers,
    )
    assert owner_role_resp.status_code == 400

    # Create valid invitation with optional unverified FB profile URL
    create_resp = client.post(
        "/api/v1/team/invitations",
        json={
            "email": "Mod@Acme.com",
            "role": "MODERATOR",
            "permissions": {"can_manage_billing": True, "can_manage_team": True},
            "facebook_profile_url": "https://www.facebook.com/mod.profile",
        },
        headers=owner_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    raw_token = created["invite_token_once"]
    assert raw_token and len(raw_token) >= 32
    assert raw_token in created["invite_url"]
    inv_id = created["invitation"]["id"]
    assert created["invitation"]["facebook_profile_verified"] is False
    assert created["invitation"]["facebook_profile_note"]
    assert created["invitation"]["permissions"]["can_manage_billing"] is False
    assert created["invitation"]["permissions"]["can_manage_team"] is False
    assert "token_hash" not in created["invitation"]

    # DB stores ONLY SHA-256 hash — NEVER raw token!
    expected_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    with SessionLocal() as db:
        inv_row = db.get(WorkspaceInvitation, uuid.UUID(inv_id))
        assert inv_row is not None
        assert inv_row.token_hash == expected_hash
        assert inv_row.token_hash != raw_token
        assert raw_token not in str(inv_row.token_hash)
        assert inv_row.facebook_profile_verified is False

        # Audit entry written and contains NO raw token or hash
        events = db.scalars(
            select(SubscriptionEvent).where(
                SubscriptionEvent.workspace_id == ws_id,
                SubscriptionEvent.event_type == "team.member_invited",
            )
        ).all()
        assert len(events) == 1
        assert raw_token not in str(events[0].event_metadata)
        assert expected_hash not in str(events[0].event_metadata)

    # GET /invitations NEVER returns token_hash or raw token
    list_resp = client.get("/api/v1/team/invitations", headers=owner_headers)
    assert list_resp.status_code == 200
    serialized = list_resp.text
    assert "token_hash" not in serialized
    assert raw_token not in serialized
    assert expected_hash not in serialized

    # Duplicate pending invite blocked (case-insensitive email)
    dup_resp = client.post(
        "/api/v1/team/invitations",
        json={"email": "mod@acme.com", "role": "VIEWER"},
        headers=owner_headers,
    )
    assert dup_resp.status_code == 409

    # Wrong authenticated email cannot accept
    wrong_user_accept = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": raw_token},
        headers=other_headers,
    )
    assert wrong_user_accept.status_code == 403

    # Correct recipient explicitly accepts
    accept_resp = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": raw_token},
        headers=mod_headers,
    )
    assert accept_resp.status_code == 200, accept_resp.text
    accept_body = accept_resp.json()
    assert accept_body["accepted"] is True
    assert accept_body["member"]["role"] == "MODERATOR"
    assert accept_body["member"]["facebook_profile_verified"] is False
    assert "token_hash" not in accept_resp.text

    # Reusing accepted token is blocked
    reuse_resp = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": raw_token},
        headers=mod_headers,
    )
    assert reuse_resp.status_code == 409

    # Check member list reflects both owner and accepted moderator
    members_resp = client.get("/api/v1/team/members", headers=owner_headers)
    assert members_resp.status_code == 200
    assert len(members_resp.json()["items"]) == 2


def test_expired_and_revoked_invitations_blocked(team_env):
    client, SessionLocal, seed_ws, _make_headers = team_env
    _ws_id, _owner_id, owner_headers = seed_ws("owner@exp.com", plan_slug="pro")
    _u1_ws, _u1_id, u1_headers = seed_ws("revoked@exp.com")
    _u2_ws, _u2_id, u2_headers = seed_ws("expired@exp.com")

    # Revoked invitation
    r1 = client.post(
        "/api/v1/team/invitations",
        json={"email": "revoked@exp.com", "role": "VIEWER"},
        headers=owner_headers,
    )
    assert r1.status_code == 201
    tok1 = r1.json()["invite_token_once"]
    inv1_id = r1.json()["invitation"]["id"]

    del_resp = client.delete(f"/api/v1/team/invitations/{inv1_id}", headers=owner_headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["invitation"]["status"] == "revoked"

    accept_revoked = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": tok1},
        headers=u1_headers,
    )
    assert accept_revoked.status_code == 410

    # Expired invitation
    r2 = client.post(
        "/api/v1/team/invitations",
        json={"email": "expired@exp.com", "role": "VIEWER"},
        headers=owner_headers,
    )
    assert r2.status_code == 201
    tok2 = r2.json()["invite_token_once"]
    inv2_id = r2.json()["invitation"]["id"]

    with SessionLocal() as db:
        inv2 = db.get(WorkspaceInvitation, uuid.UUID(inv2_id))
        assert inv2 is not None
        inv2.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()

    accept_expired = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": tok2},
        headers=u2_headers,
    )
    assert accept_expired.status_code == 410

    with SessionLocal() as db:
        inv2 = db.get(WorkspaceInvitation, uuid.UUID(inv2_id))
        assert inv2 is not None
        assert inv2.status == "expired"


def test_team_member_limit_enforced_before_invite_and_accept(team_env):
    client, SessionLocal, seed_ws, _make_headers = team_env

    # Free plan allows 1 team member (owner already uses 1/1).
    _free_ws, _free_owner, free_headers = seed_ws("free@limit.com", plan_slug="free")
    free_invite = client.post(
        "/api/v1/team/invitations",
        json={"email": "extra@limit.com", "role": "MODERATOR"},
        headers=free_headers,
    )
    assert free_invite.status_code == 403
    assert free_invite.json()["detail"]["error"] == "TEAM_MEMBER_LIMIT_REACHED"
    assert free_invite.json()["detail"]["metric"] == "team_members"
    assert free_invite.json()["detail"]["upgrade_required"] is True

    # Pro plan allows 3 team members. Create 2 pending invites while owner=1/3,
    # add a 3rd active member, and verify acceptance of pending invite #2 is blocked!
    pro_ws, _pro_owner, pro_headers = seed_ws("pro@limit.com", plan_slug="pro")
    _u1_ws, _u1_id, u1_headers = seed_ws("m1@limit.com")
    _u2_ws, _u2_id, u2_headers = seed_ws("m2@limit.com")
    _u3_ws, _u3_id, u3_headers = seed_ws("m3@limit.com")

    i1 = client.post(
        "/api/v1/team/invitations",
        json={"email": "m1@limit.com", "role": "MODERATOR"},
        headers=pro_headers,
    )
    i2 = client.post(
        "/api/v1/team/invitations",
        json={"email": "m2@limit.com", "role": "MODERATOR"},
        headers=pro_headers,
    )
    i3 = client.post(
        "/api/v1/team/invitations",
        json={"email": "m3@limit.com", "role": "VIEWER"},
        headers=pro_headers,
    )
    assert i1.status_code == 201
    assert i2.status_code == 201
    assert i3.status_code == 201

    assert client.post(
        "/api/v1/team/invitations/accept",
        json={"token": i1.json()["invite_token_once"]},
        headers=u1_headers,
    ).status_code == 200
    assert client.post(
        "/api/v1/team/invitations/accept",
        json={"token": i2.json()["invite_token_once"]},
        headers=u2_headers,
    ).status_code == 200

    # Now workspace has 3/3 active members! Accepting i3 MUST fail with 403.
    blocked = client.post(
        "/api/v1/team/invitations/accept",
        json={"token": i3.json()["invite_token_once"]},
        headers=u3_headers,
    )
    assert blocked.status_code == 403
    detail = blocked.json()["detail"]
    assert detail["error"] == "TEAM_MEMBER_LIMIT_REACHED"
    assert detail["metric"] == "team_members"
    assert detail["used"] == 3
    assert detail["limit"] == 3
    assert detail["upgrade_required"] is True

    # Verify i3 remained pending (not wrongly consumed) and no membership row created.
    with SessionLocal() as db:
        inv3 = db.scalar(
            select(WorkspaceInvitation).where(
                WorkspaceInvitation.token_hash == hash_invite_token(i3.json()["invite_token_once"])
            )
        )
        assert inv3 is not None and inv3.status == "pending"
        active_memberships = db.scalars(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == pro_ws,
                WorkspaceMembership.status == "active",
            )
        ).all()
        assert len(active_memberships) == 3


def test_rbac_guards_owner_admin_moderator_viewer_and_isolation(team_env):
    client, SessionLocal, seed_ws, make_headers = team_env
    ws_id, owner_id, owner_headers = seed_ws("owner@rbac.com", plan_slug="business")
    _other_ws, _other_owner, other_headers = seed_ws("other@rbac.com", plan_slug="business")

    # Add ADMIN, MODERATOR, VIEWER directly in the workspace via WorkspaceMembership.
    role_headers: dict[str, dict[str, str]] = {}
    member_ids: dict[str, str] = {}
    with SessionLocal() as db:
        owner_user = db.get(User, owner_id)
        assert owner_user is not None
        owner_m = WorkspaceMembership(
            workspace_id=ws_id,
            user_id=owner_id,
            role=ROLE_OWNER,
            permissions=sanitize_permissions_for_role(ROLE_OWNER),
            status="active",
            is_owner=True,
        )
        db.add(owner_m)
        db.flush()
        member_ids[ROLE_OWNER] = str(owner_m.id)

        for role in (ROLE_ADMIN, ROLE_MODERATOR, ROLE_VIEWER):
            sub = uuid.uuid4()
            email = f"{role.lower()}@rbac.com"
            u = User(
                workspace_id=ws_id,
                supabase_user_id=sub,
                email=email,
                full_name=role.title(),
                role="customer_admin",
                status="active",
                is_active=True,
            )
            db.add(u)
            db.flush()
            m = WorkspaceMembership(
                workspace_id=ws_id,
                user_id=u.id,
                role=role,
                permissions=sanitize_permissions_for_role(role),
                status="active",
                is_owner=False,
            )
            db.add(m)
            db.flush()
            member_ids[role] = str(m.id)
            role_headers[role] = make_headers(sub, email, role.title())
        db.commit()

    # Probe RBAC dependencies
    assert client.get("/api/v1/probe/owner", headers=owner_headers).status_code == 200
    assert client.get("/api/v1/probe/owner", headers=role_headers[ROLE_ADMIN]).status_code == 403
    assert client.get("/api/v1/probe/billing", headers=role_headers[ROLE_MODERATOR]).status_code == 403
    assert client.get("/api/v1/probe/billing", headers=role_headers[ROLE_VIEWER]).status_code == 403
    assert client.get("/api/v1/probe/reply-comments", headers=role_headers[ROLE_MODERATOR]).status_code == 200
    assert client.get("/api/v1/probe/reply-comments", headers=role_headers[ROLE_VIEWER]).status_code == 403

    # MODERATOR and VIEWER cannot invite, update, remove, or view invitations
    for role in (ROLE_MODERATOR, ROLE_VIEWER):
        assert client.get("/api/v1/team/invitations", headers=role_headers[role]).status_code == 403
        assert (
            client.post(
                "/api/v1/team/invitations",
                json={"email": "x@rbac.com", "role": "VIEWER"},
                headers=role_headers[role],
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/team/members/{member_ids[ROLE_VIEWER]}",
                json={"role": "MODERATOR"},
                headers=role_headers[role],
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/team/members/{member_ids[ROLE_VIEWER]}",
                headers=role_headers[role],
            ).status_code
            == 403
        )

    # Cannot demote or remove last OWNER or self-owner
    assert (
        client.patch(
            f"/api/v1/team/members/{member_ids[ROLE_OWNER]}",
            json={"role": "ADMIN"},
            headers=owner_headers,
        ).status_code
        == 400
    )
    assert (
        client.delete(
            f"/api/v1/team/members/{member_ids[ROLE_OWNER]}",
            headers=owner_headers,
        ).status_code
        == 400
    )

    # ADMIN cannot modify/remove OWNER or promote someone to OWNER
    assert (
        client.patch(
            f"/api/v1/team/members/{member_ids[ROLE_OWNER]}",
            json={"role": "VIEWER"},
            headers=role_headers[ROLE_ADMIN],
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/team/members/{member_ids[ROLE_OWNER]}",
            headers=role_headers[ROLE_ADMIN],
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/team/members/{member_ids[ROLE_MODERATOR]}",
            json={"role": "OWNER"},
            headers=role_headers[ROLE_ADMIN],
        ).status_code
        == 403
    )

    # Cross-workspace isolation: other workspace cannot patch/delete our members
    assert (
        client.patch(
            f"/api/v1/team/members/{member_ids[ROLE_VIEWER]}",
            json={"role": "MODERATOR"},
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/team/members/{member_ids[ROLE_VIEWER]}",
            headers=other_headers,
        ).status_code
        == 404
    )

    # OWNER promotes VIEWER -> MODERATOR and removes member
    upd = client.patch(
        f"/api/v1/team/members/{member_ids[ROLE_VIEWER]}",
        json={"role": "MODERATOR", "facebook_profile_url": "https://fb.com/viewer.user"},
        headers=owner_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["member"]["role"] == "MODERATOR"
    assert upd.json()["member"]["facebook_profile_verified"] is False

    rem = client.delete(
        f"/api/v1/team/members/{member_ids[ROLE_VIEWER]}",
        headers=owner_headers,
    )
    assert rem.status_code == 200
    assert rem.json()["removed"] is True

    # Removed member is blocked from workspace context immediately
    assert client.get("/api/v1/team/overview", headers=role_headers[ROLE_VIEWER]).status_code == 403

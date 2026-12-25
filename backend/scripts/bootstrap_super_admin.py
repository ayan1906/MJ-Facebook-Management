"""Idempotent backend-only Super Admin bootstrap script.

Reads SUPER_ADMIN_EMAIL (default: adasr0099@gmail.com) and SUPER_ADMIN_PASSWORD
from backend/.env or environment variables. Never hardcodes credentials.
"""
import sys
from pathlib import Path
import uuid

import httpx
from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.workspace import Workspace  # noqa: E402
from app.services.audit_service import record_audit_log  # noqa: E402


def _ensure_supabase_auth_user(
    supabase_url: str,
    service_role_key: str,
    email: str,
    password: str,
) -> uuid.UUID:
    """Create or locate the Super Admin user in Supabase Auth via Admin API."""
    base_url = supabase_url.rstrip("/")
    headers = {
        "apikey": service_role_key,
        "Authorization": f"Bearer {service_role_key}",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=15.0) as client:
        # Check if user already exists in Supabase Auth
        list_resp = client.get(
            f"{base_url}/auth/v1/admin/users",
            headers=headers,
            params={"page": 1, "per_page": 200},
        )
        list_resp.raise_for_status()
        users = list_resp.json().get("users", [])
        for auth_user in users:
            if (auth_user.get("email") or "").strip().lower() == email:
                return uuid.UUID(str(auth_user["id"]))

        if not password:
            raise RuntimeError(
                "SUPER_ADMIN_PASSWORD must be set in backend/.env to create the initial Super Admin in Supabase Auth."
            )

        create_resp = client.post(
            f"{base_url}/auth/v1/admin/users",
            headers=headers,
            json={
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {"full_name": "Platform Super Admin"},
            },
        )
        create_resp.raise_for_status()
        created = create_resp.json()
        return uuid.UUID(str(created["id"]))


def bootstrap_super_admin() -> None:
    """Idempotently provision the initial Super Admin in Supabase Auth and PostgreSQL."""
    settings = get_settings()
    if SessionLocal is None:
        raise RuntimeError("DATABASE_URL is not configured in backend/.env.")

    email = settings.super_admin_email.strip().lower()
    if not email:
        raise RuntimeError("SUPER_ADMIN_EMAIL must not be empty.")

    supabase_user_id = None
    if settings.supabase_url and settings.supabase_service_role_key:
        supabase_user_id = _ensure_supabase_auth_user(
            supabase_url=settings.supabase_url,
            service_role_key=settings.supabase_service_role_key,
            email=email,
            password=settings.super_admin_password,
        )
    else:
        print(
            "WARNING: SUPABASE_SERVICE_ROLE_KEY is not set; skipping Supabase Auth API creation. "
            "Set SUPABASE_SERVICE_ROLE_KEY and SUPER_ADMIN_PASSWORD in backend/.env for full auth bootstrap."
        )

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            workspace = db.scalar(select(Workspace).where(Workspace.slug == "mj-platform-admin"))
            if workspace is None:
                workspace = Workspace(
                    name="MJ Platform Admin",
                    slug="mj-platform-admin",
                    status="active",
                )
                db.add(workspace)
                db.flush()

            user = User(
                workspace_id=workspace.id,
                supabase_user_id=supabase_user_id,
                email=email,
                full_name="Platform Super Admin",
                role="super_admin",
                status="active",
                is_active=True,
            )
            db.add(user)
            db.flush()
            record_audit_log(
                db,
                admin_user_id=user.id,
                action_type="bootstrap_super_admin",
                target_type="user",
                target_id=str(user.id),
                result="success",
                metadata={"email": email},
            )
            db.commit()
            print(f"Created Super Admin record for {email}.")
        else:
            changed = False
            if user.role != "super_admin":
                user.role = "super_admin"
                changed = True
            if user.status != "active" or not user.is_active:
                user.status = "active"
                user.is_active = True
                changed = True
            if supabase_user_id and user.supabase_user_id is None:
                user.supabase_user_id = supabase_user_id
                changed = True
            if changed:
                db.commit()
                print(f"Verified and updated Super Admin record for {email}.")
            else:
                print(f"Super Admin record for {email} already exists and is up to date.")

    print("SECURITY REMINDER: Change the initial Super Admin password after first login and enable MFA.")


if __name__ == "__main__":
    bootstrap_super_admin()

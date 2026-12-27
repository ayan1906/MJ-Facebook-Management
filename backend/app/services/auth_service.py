from datetime import datetime, timedelta, timezone
import re
from typing import Optional
import uuid

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from app.models.reply_setting import ReplySetting
from app.models.user import User
from app.models.workspace import Workspace

LAST_LOGIN_UPDATE_INTERVAL = timedelta(minutes=5)


def _build_workspace_slug(base_name: str) -> str:
    """Generate a clean unique slug for a newly created workspace."""
    slug_base = re.sub(r"[^a-z0-9]+", "-", base_name.lower()).strip("-") or "workspace"
    suffix = uuid.uuid4().hex[:8]
    return f"{slug_base[:80]}-{suffix}"


def sync_user_and_workspace(
    db: Session,
    supabase_user_id: uuid.UUID,
    email: str,
    full_name: Optional[str] = None,
) -> User:
    """Find or atomically create the customer_admin user and default workspace."""
    normalized_email = email.strip().lower()
    now = datetime.now(timezone.utc)

    existing_user = db.scalar(
        select(User)
        .options(joinedload(User.workspace))
        .where((User.supabase_user_id == supabase_user_id) | (User.email == normalized_email))
    )
    if existing_user is not None:
        needs_commit = False
        if existing_user.supabase_user_id is None:
            existing_user.supabase_user_id = supabase_user_id
            needs_commit = True
        if full_name and not existing_user.full_name:
            existing_user.full_name = full_name
            needs_commit = True

        last_login = existing_user.last_login_at
        if last_login is not None and last_login.tzinfo is None:
            last_login = last_login.replace(tzinfo=timezone.utc)
        if last_login is None or (now - last_login) > LAST_LOGIN_UPDATE_INTERVAL:
            # Atomic conditional update avoids write-lock contention across concurrent
            # dashboard/billing requests and never fails a read if DB is briefly busy.
            cutoff = now - LAST_LOGIN_UPDATE_INTERVAL
            try:
                db.execute(
                    update(User)
                    .where(
                        User.id == existing_user.id,
                        (User.last_login_at.is_(None)) | (User.last_login_at < cutoff),
                    )
                    .values(last_login_at=now)
                    .execution_options(synchronize_session=False)
                )
                db.commit()
                if needs_commit:
                    db.refresh(existing_user)
            except SQLAlchemyError:
                db.rollback()
        elif needs_commit:
            db.commit()
            db.refresh(existing_user)
        return existing_user

    display_name = (full_name or normalized_email.split("@")[0] or "My").strip()
    workspace_name = f"{display_name}'s Workspace"[:120]

    try:
        workspace = Workspace(
            name=workspace_name,
            slug=_build_workspace_slug(display_name),
            status="active",
        )
        db.add(workspace)
        db.flush()

        # Normal sign-ups always receive customer_admin; never auto-promote by email
        user = User(
            workspace_id=workspace.id,
            supabase_user_id=supabase_user_id,
            email=normalized_email,
            full_name=full_name,
            role="customer_admin",
            status="active",
            is_active=True,
            last_login_at=now,
        )
        db.add(user)

        default_settings = ReplySetting(workspace_id=workspace.id)
        db.add(default_settings)

        db.commit()
        db.refresh(user)
        return user
    except IntegrityError:
        db.rollback()
        concurrent_user = db.scalar(
            select(User)
            .options(joinedload(User.workspace))
            .where((User.supabase_user_id == supabase_user_id) | (User.email == normalized_email))
        )
        if concurrent_user is not None:
            return concurrent_user
        raise

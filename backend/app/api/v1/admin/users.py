from datetime import date, datetime, timezone
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.subscription import Subscription
from app.models.user import User
from app.models.workspace import Workspace
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/users", tags=["admin-users"])


class UserStatusUpdate(BaseModel):
    status: str


@router.get("")
def list_users(
    search: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    plan: Optional[str] = None,
    registered_after: Optional[date] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List registered users in a single joined query with window total count."""
    stmt = (
        select(
            User.id,
            User.email,
            User.full_name,
            User.role,
            User.status,
            User.is_active,
            User.workspace_id,
            User.created_at,
            User.last_login_at,
            Workspace.name.label("workspace_name"),
            func.coalesce(Subscription.plan_name, "free").label("plan_name"),
            func.count(User.id).over().label("total_count"),
        )
        .outerjoin(Workspace, Workspace.id == User.workspace_id)
        .outerjoin(Subscription, Subscription.workspace_id == User.workspace_id)
    )

    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(User.email.ilike(term), User.full_name.ilike(term)))
    if status_filter and status_filter != "all":
        stmt = stmt.where(User.status == status_filter)
    if plan and plan != "all":
        stmt = stmt.where(func.coalesce(Subscription.plan_name, "free") == plan)
    if registered_after:
        dt = datetime.combine(registered_after, datetime.min.time(), tzinfo=timezone.utc)
        stmt = stmt.where(User.created_at >= dt)

    rows = db.execute(
        stmt.order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    total = int(rows[0].total_count) if rows else 0
    items = [
        {
            "id": str(r.id),
            "email": r.email,
            "full_name": r.full_name,
            "role": r.role,
            "status": r.status,
            "is_active": r.is_active,
            "workspace_id": str(r.workspace_id),
            "workspace_name": r.workspace_name,
            "plan_name": r.plan_name,
            "created_at": r.created_at.isoformat(),
            "last_login_at": r.last_login_at.isoformat() if r.last_login_at else None,
        }
        for r in rows
    ]

    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/{user_id}")
def get_user_detail(user_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return user details, workspace, pages, usage, and subscription (no secrets)."""
    user = db.scalar(
        select(User).options(joinedload(User.workspace)).where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    pages = db.scalars(
        select(FacebookPage).where(FacebookPage.workspace_id == user.workspace_id)
    ).all()
    sub = db.scalar(select(Subscription).where(Subscription.workspace_id == user.workspace_id))
    comment_usage = (
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                ReplyLog.workspace_id == user.workspace_id,
                func.lower(ReplyLog.platform) == "comment",
            )
        )
        or 0
    )
    message_usage = (
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                ReplyLog.workspace_id == user.workspace_id,
                func.lower(ReplyLog.platform) == "messenger",
            )
        )
        or 0
    )

    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "status": user.status,
            "is_active": user.is_active,
            "created_at": user.created_at.isoformat(),
            "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        },
        "workspace": {
            "id": str(user.workspace.id),
            "name": user.workspace.name,
            "status": user.workspace.status,
        }
        if user.workspace
        else None,
        "pages": [
            {
                "id": str(p.id),
                "name": p.name,
                "fb_page_id": p.fb_page_id,
                "is_connected": p.is_connected,
                "automation_enabled": p.automation_enabled,
            }
            for p in pages
        ],
        "usage": {
            "comments_processed": int(comment_usage),
            "messages_processed": int(message_usage),
        },
        "subscription": {
            "plan_name": sub.plan_name,
            "status": sub.status,
            "daily_reply_limit": sub.daily_reply_limit,
        }
        if sub
        else None,
    }


@router.patch("/{user_id}/status")
def update_user_status(
    user_id: uuid.UUID,
    payload: UserStatusUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Activate, suspend, or reactivate a customer account."""
    if payload.status not in {"active", "suspended"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status must be 'active' or 'suspended'.",
        )

    target = db.scalar(select(User).where(User.id == user_id))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if target.id == admin_user.id or target.role == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot suspend or modify a Super Admin account.",
        )

    target.status = payload.status
    target.is_active = payload.status == "active"

    action_type = "suspend_user" if payload.status == "suspended" else "reactivate_user"
    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type=action_type,
        target_type="user",
        target_id=str(target.id),
        result="success",
        metadata={"email": target.email, "new_status": payload.status},
    )
    db.commit()

    return {"id": str(target.id), "status": target.status, "is_active": target.is_active}


@router.delete("/{user_id}")
def delete_user(
    user_id: uuid.UUID,
    confirm: bool = Query(default=False),
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Safely deactivate/soft-delete a user account with explicit confirmation."""
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirmation is required (?confirm=true) to delete a user.",
        )

    target = db.scalar(select(User).where(User.id == user_id))
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if target.id == admin_user.id or target.role == "super_admin":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete a Super Admin account.",
        )

    target.status = "deleted"
    target.is_active = False

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="delete_user",
        target_type="user",
        target_id=str(target.id),
        result="success",
        metadata={"email": target.email, "mode": "soft_delete"},
    )
    db.commit()

    return {"id": str(target.id), "status": target.status, "is_active": target.is_active}

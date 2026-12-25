from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.subscription import Subscription
from app.models.user import User
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/subscriptions", tags=["admin-subscriptions"])


class SubscriptionUpdate(BaseModel):
    plan_name: Optional[str] = None
    status: Optional[str] = None
    daily_reply_limit: Optional[int] = None


@router.get("")
def list_subscriptions(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List customer workspace subscriptions."""
    stmt = select(Subscription).options(joinedload(Subscription.workspace))
    if status_filter and status_filter != "all":
        stmt = stmt.where(Subscription.status == status_filter)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        db.scalars(
            stmt.order_by(Subscription.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .unique()
        .all()
    )

    return {
        "items": [
            {
                "id": str(s.id),
                "workspace_id": str(s.workspace_id),
                "workspace_name": s.workspace.name if s.workspace else None,
                "plan_name": s.plan_name,
                "status": s.status,
                "daily_reply_limit": s.daily_reply_limit,
                "current_period_end": s.current_period_end.isoformat()
                if s.current_period_end
                else None,
            }
            for s in rows
        ],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


@router.patch("/{subscription_id}")
def update_subscription(
    subscription_id: uuid.UUID,
    payload: SubscriptionUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a workspace subscription plan, status, or limit."""
    sub = db.scalar(select(Subscription).where(Subscription.id == subscription_id))
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found.")

    if payload.plan_name is not None:
        sub.plan_name = payload.plan_name.strip().lower()
    if payload.status is not None:
        sub.status = payload.status.strip().lower()
    if payload.daily_reply_limit is not None:
        sub.daily_reply_limit = payload.daily_reply_limit

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="update_subscription",
        target_type="subscription",
        target_id=str(sub.id),
        result="success",
        metadata={"plan_name": sub.plan_name, "status": sub.status},
    )
    db.commit()

    return {
        "id": str(sub.id),
        "plan_name": sub.plan_name,
        "status": sub.status,
        "daily_reply_limit": sub.daily_reply_limit,
    }

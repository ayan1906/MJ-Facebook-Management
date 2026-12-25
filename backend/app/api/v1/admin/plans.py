from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.plan import Plan
from app.models.user import User
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/plans", tags=["admin-plans"])


class PlanCreate(BaseModel):
    code: str
    name: str
    description: Optional[str] = None
    daily_reply_limit: int = 100
    monthly_price_cents: int = 0
    is_active: bool = True


class PlanUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    daily_reply_limit: Optional[int] = None
    monthly_price_cents: Optional[int] = None
    is_active: Optional[bool] = None


@router.get("")
def list_plans(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List all configured subscription plans."""
    plans = db.scalars(select(Plan).order_by(Plan.monthly_price_cents.asc())).all()
    return {
        "items": [
            {
                "id": str(p.id),
                "code": p.code,
                "name": p.name,
                "description": p.description,
                "daily_reply_limit": p.daily_reply_limit,
                "monthly_price_cents": p.monthly_price_cents,
                "is_active": p.is_active,
            }
            for p in plans
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_plan(
    payload: PlanCreate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a subscription plan."""
    code = payload.code.strip().lower()
    if db.scalar(select(Plan).where(Plan.code == code)) is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Plan code already exists.")

    plan = Plan(
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        daily_reply_limit=payload.daily_reply_limit,
        monthly_price_cents=payload.monthly_price_cents,
        is_active=payload.is_active,
    )
    db.add(plan)
    db.flush()
    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="create_plan",
        target_type="plan",
        target_id=str(plan.id),
        result="success",
        metadata={"code": plan.code, "daily_reply_limit": plan.daily_reply_limit},
    )
    db.commit()
    return {"id": str(plan.id), "code": plan.code, "name": plan.name}


@router.patch("/{plan_id}")
def update_plan(
    plan_id: uuid.UUID,
    payload: PlanUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update plan limits or status."""
    plan = db.scalar(select(Plan).where(Plan.id == plan_id))
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")

    if payload.name is not None:
        plan.name = payload.name.strip()
    if payload.description is not None:
        plan.description = payload.description
    if payload.daily_reply_limit is not None:
        plan.daily_reply_limit = payload.daily_reply_limit
    if payload.monthly_price_cents is not None:
        plan.monthly_price_cents = payload.monthly_price_cents
    if payload.is_active is not None:
        plan.is_active = payload.is_active

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="update_plan_limits",
        target_type="plan",
        target_id=str(plan.id),
        result="success",
        metadata={"code": plan.code, "daily_reply_limit": plan.daily_reply_limit},
    )
    db.commit()
    return {
        "id": str(plan.id),
        "code": plan.code,
        "name": plan.name,
        "daily_reply_limit": plan.daily_reply_limit,
        "is_active": plan.is_active,
    }

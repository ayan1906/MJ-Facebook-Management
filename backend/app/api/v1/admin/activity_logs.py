import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.audit_log import AdminAuditLog
from app.models.user import User

router = APIRouter(prefix="/activity-logs", tags=["admin-activity-logs"])


@router.get("")
def list_activity_logs(
    action_type: Optional[str] = None,
    target_type: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List immutable Super Admin audit logs in a single joined query."""
    stmt = (
        select(
            AdminAuditLog.id,
            AdminAuditLog.admin_user_id,
            AdminAuditLog.action_type,
            AdminAuditLog.target_type,
            AdminAuditLog.target_id,
            AdminAuditLog.result,
            AdminAuditLog.metadata_json,
            AdminAuditLog.created_at,
            User.email.label("admin_email"),
            func.count(AdminAuditLog.id).over().label("total_count"),
        )
        .outerjoin(User, User.id == AdminAuditLog.admin_user_id)
    )
    if action_type and action_type != "all":
        stmt = stmt.where(AdminAuditLog.action_type == action_type)
    if target_type and target_type != "all":
        stmt = stmt.where(AdminAuditLog.target_type == target_type)

    rows = db.execute(
        stmt.order_by(AdminAuditLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    total = int(rows[0].total_count) if rows else 0
    items = [
        {
            "id": str(r.id),
            "admin_user_id": str(r.admin_user_id) if r.admin_user_id else None,
            "admin_email": r.admin_email,
            "action_type": r.action_type,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "result": r.result,
            "metadata": json.loads(r.metadata_json) if r.metadata_json else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]

    return {"items": items, "total": total, "page": page, "page_size": page_size}

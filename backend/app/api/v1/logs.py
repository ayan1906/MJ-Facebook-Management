from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.user import User

router = APIRouter(prefix="/logs", tags=["logs"])


@router.get("")
def list_reply_logs(
    page_id: Optional[uuid.UUID] = None,
    platform: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace-scoped reply audit logs with pagination and filters."""
    stmt = (
        select(
            ReplyLog,
            FacebookPage.name.label("page_name"),
            func.count(ReplyLog.id).over().label("total_count"),
        )
        .outerjoin(FacebookPage, FacebookPage.id == ReplyLog.facebook_page_id)
        .where(ReplyLog.workspace_id == current_user.workspace_id)
    )
    if page_id is not None:
        stmt = stmt.where(ReplyLog.facebook_page_id == page_id)
    if platform and platform != "all":
        stmt = stmt.where(func.lower(ReplyLog.platform) == platform.lower())
    if status_filter and status_filter != "all":
        stmt = stmt.where(ReplyLog.status == status_filter)

    rows = db.execute(
        stmt.order_by(ReplyLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    total = int(rows[0].total_count) if rows else 0
    return {
        "items": [
            {
                "id": str(r.ReplyLog.id),
                "facebook_page_id": str(r.ReplyLog.facebook_page_id)
                if r.ReplyLog.facebook_page_id
                else None,
                "page_name": r.page_name,
                "platform": r.ReplyLog.platform,
                "reply_mode": r.ReplyLog.reply_mode,
                "ai_provider": r.ReplyLog.ai_provider,
                "ai_model": r.ReplyLog.ai_model,
                "customer_name": r.ReplyLog.customer_name,
                "original_text": r.ReplyLog.original_text,
                "generated_reply": r.ReplyLog.generated_reply,
                "rule_used": r.ReplyLog.rule_used,
                "meta_reply_id": r.ReplyLog.meta_reply_id,
                "status": r.ReplyLog.status,
                "error_message": r.ReplyLog.error_message,
                "created_at": r.ReplyLog.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }

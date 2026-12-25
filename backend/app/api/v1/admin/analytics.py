from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.reply_log import ReplyLog
from app.models.subscription import Subscription
from app.models.user import User
from app.models.workspace import Workspace

router = APIRouter(prefix="/analytics", tags=["admin-analytics"])


def _platform_analytics(db: Session, platform_name: str) -> dict[str, Any]:
    total = (
        db.scalar(select(func.count(ReplyLog.id)).where(ReplyLog.platform == platform_name)) or 0
    )
    success = (
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                ReplyLog.platform == platform_name, ReplyLog.status == "success"
            )
        )
        or 0
    )
    failed = (
        db.scalar(
            select(func.count(ReplyLog.id)).where(
                ReplyLog.platform == platform_name, ReplyLog.status == "failed"
            )
        )
        or 0
    )

    day_col = func.date(ReplyLog.created_at)
    daily_rows = db.execute(
        select(day_col.label("day"), func.count(ReplyLog.id).label("count"))
        .where(ReplyLog.platform == platform_name)
        .group_by(day_col)
        .order_by(day_col)
    ).all()

    by_workspace = db.execute(
        select(Workspace.name, func.count(ReplyLog.id).label("count"))
        .join(Workspace, Workspace.id == ReplyLog.workspace_id)
        .where(ReplyLog.platform == platform_name)
        .group_by(Workspace.id, Workspace.name)
        .order_by(func.count(ReplyLog.id).desc())
        .limit(10)
    ).all()

    return {
        "total": int(total),
        "success": int(success),
        "failed": int(failed),
        "daily_volume": [{"date": str(r.day), "count": int(r.count)} for r in daily_rows],
        "by_workspace": [{"workspace": r.name, "count": int(r.count)} for r in by_workspace],
    }


@router.get("/messages")
def get_message_analytics(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return real Messenger processing analytics."""
    return _platform_analytics(db, "Messenger")


@router.get("/comments")
def get_comment_analytics(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return real Comment processing analytics."""
    return _platform_analytics(db, "Comment")


@router.get("/usage")
def get_usage_reports(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return real usage reports by workspace, user, and subscription plan."""
    by_workspace = db.execute(
        select(
            Workspace.id,
            Workspace.name,
            func.count(ReplyLog.id).label("total_replies"),
        )
        .outerjoin(ReplyLog, ReplyLog.workspace_id == Workspace.id)
        .group_by(Workspace.id, Workspace.name)
        .order_by(func.count(ReplyLog.id).desc())
        .limit(20)
    ).all()

    by_plan = db.execute(
        select(
            func.coalesce(Subscription.plan_name, "free").label("plan_name"),
            func.count(Workspace.id).label("workspaces"),
        )
        .outerjoin(Subscription, Subscription.workspace_id == Workspace.id)
        .group_by(func.coalesce(Subscription.plan_name, "free"))
    ).all()

    total_users = db.scalar(select(func.count(User.id))) or 0

    return {
        "total_users": int(total_users),
        "by_workspace": [
            {"workspace_id": str(r.id), "workspace": r.name, "total_replies": int(r.total_replies)}
            for r in by_workspace
        ],
        "by_plan": [{"plan": r.plan_name, "workspaces": int(r.workspaces)} for r in by_plan],
    }

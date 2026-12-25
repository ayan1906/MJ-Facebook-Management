from datetime import date, datetime, timedelta, timezone
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.comment import Comment
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerMessage
from app.models.reply_log import ReplyLog
from app.models.user import User
from app.models.workspace import Workspace

router = APIRouter(prefix="/dashboard", tags=["admin-dashboard"])

_DASHBOARD_CACHE: dict[tuple[str, Optional[date], Optional[date]], tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 15.0


def _resolve_date_range(
    range_key: str,
    start_date: Optional[date],
    end_date: Optional[date],
) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    if range_key == "today":
        return today_start, now
    if range_key == "30d":
        return today_start - timedelta(days=29), now
    if range_key == "90d":
        return today_start - timedelta(days=89), now
    if range_key == "custom" and start_date and end_date:
        s = datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc)
        e = datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc)
        return s, e
    return today_start - timedelta(days=6), now


@router.get("")
def get_admin_dashboard(
    range: str = Query(default="7d", pattern="^(today|7d|30d|90d|custom)$"),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real database-backed platform statistics using minimal round-trips."""
    cache_key = (range, start_date, end_date)
    now_mono = time.monotonic()
    cached = _DASHBOARD_CACHE.get(cache_key)
    if cached and (now_mono - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    start_dt, end_dt = _resolve_date_range(range, start_date, end_date)
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    # Single combined scalar-subquery round-trip for all summary metrics
    user_stats = select(
        func.count(User.id).label("total_users"),
        func.coalesce(func.sum(case((User.status == "active", 1), else_=0)), 0).label("active_users"),
        func.coalesce(func.sum(case((User.created_at >= today_start, 1), else_=0)), 0).label("new_today"),
        func.coalesce(func.sum(case((User.created_at >= month_start, 1), else_=0)), 0).label("new_month"),
    ).subquery()

    page_stats = select(
        func.count(FacebookPage.id).label("total_pages"),
        func.coalesce(
            func.sum(
                case(
                    (
                        (FacebookPage.is_connected.is_(True))
                        & (FacebookPage.automation_enabled.is_(True)),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("active_auto"),
        func.coalesce(
            func.sum(
                case(
                    (
                        (FacebookPage.is_connected.is_(True))
                        & (FacebookPage.automation_enabled.is_(False)),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("paused_auto"),
    ).subquery()

    log_stats = select(
        func.coalesce(
            func.sum(case((func.lower(ReplyLog.platform) == "messenger", 1), else_=0)), 0
        ).label("messages"),
        func.coalesce(
            func.sum(case((func.lower(ReplyLog.platform) == "comment", 1), else_=0)), 0
        ).label("comments"),
        func.coalesce(func.sum(case((ReplyLog.status == "failed", 1), else_=0)), 0).label("failed"),
    ).subquery()

    summary = db.execute(
        select(
            user_stats.c.total_users,
            user_stats.c.active_users,
            user_stats.c.new_today,
            user_stats.c.new_month,
            page_stats.c.total_pages,
            page_stats.c.active_auto,
            page_stats.c.paused_auto,
            log_stats.c.messages,
            log_stats.c.comments,
            log_stats.c.failed,
            select(func.count(Workspace.id)).scalar_subquery().label("workspaces"),
            select(func.count(Comment.id)).scalar_subquery().label("stored_comments"),
            select(func.count(MessengerMessage.id)).scalar_subquery().label("stored_messages"),
        )
    ).one()

    day_col = func.date(User.created_at)
    reg_rows = db.execute(
        select(day_col.label("day"), func.count(User.id).label("count"))
        .where(User.created_at >= start_dt, User.created_at <= end_dt)
        .group_by(day_col)
        .order_by(day_col)
    ).all()

    payload = {
        "range": range,
        "stats": {
            "total_users": int(summary.total_users or 0),
            "active_users": int(summary.active_users or 0),
            "new_users_today": int(summary.new_today or 0),
            "new_users_this_month": int(summary.new_month or 0),
            "total_workspaces": int(summary.workspaces or 0),
            "total_pages": int(summary.total_pages or 0),
            "active_automations": int(summary.active_auto or 0),
            "paused_automations": int(summary.paused_auto or 0),
            "total_messages_processed": int(summary.messages or 0),
            "total_comments_processed": int(summary.comments or 0),
            "failed_automations": int(summary.failed or 0),
        },
        "charts": {
            "daily_registrations": [
                {"date": str(row.day), "count": int(row.count)} for row in reg_rows
            ],
            "automation_breakdown": [
                {"name": "Active", "value": int(summary.active_auto or 0)},
                {"name": "Paused", "value": int(summary.paused_auto or 0)},
                {"name": "Failed Logs", "value": int(summary.failed or 0)},
            ],
            "raw_counts": {
                "stored_comments": int(summary.stored_comments or 0),
                "stored_messages": int(summary.stored_messages or 0),
            },
        },
    }

    _DASHBOARD_CACHE[cache_key] = (now_mono, payload)
    return payload

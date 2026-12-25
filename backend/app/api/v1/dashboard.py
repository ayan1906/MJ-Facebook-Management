from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.comment import Comment
from app.models.facebook_page import FacebookPage
from app.models.messenger import MessengerConversation, MessengerMessage
from app.models.user import User
from app.services.comment_automation_service import check_page_automation_readiness
from app.services.messenger_automation_service import check_page_messenger_readiness

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/alerts")
def get_customer_alerts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Lightweight real notification counts for the workspace header bell."""
    ws_id = current_user.workspace_id
    failed_comments = int(
        db.scalar(
            select(func.count(Comment.id)).where(
                Comment.workspace_id == ws_id,
                Comment.reply_status == "failed",
            )
        )
        or 0
    )
    failed_messages = int(
        db.scalar(
            select(func.count(MessengerMessage.id)).where(
                MessengerMessage.workspace_id == ws_id,
                MessengerMessage.delivery_status == "failed",
            )
        )
        or 0
    )
    unread_messages = int(
        db.scalar(
            select(func.coalesce(func.sum(MessengerConversation.unread_count), 0)).where(
                MessengerConversation.workspace_id == ws_id,
            )
        )
        or 0
    )
    reauth_pages = int(
        db.scalar(
            select(func.count(FacebookPage.id)).where(
                FacebookPage.workspace_id == ws_id,
                FacebookPage.is_connected.is_(True),
                FacebookPage.connection_status.in_(
                    ["needs_reauthorization", "permission_missing", "expired"]
                ),
            )
        )
        or 0
    )
    return {
        "failed_comments": failed_comments,
        "failed_messages": failed_messages,
        "unread_messages": unread_messages,
        "reauth_pages": reauth_pages,
        "total_alerts": failed_comments + failed_messages + reauth_pages,
    }


def _resolve_start_dt(range_key: str) -> Optional[datetime]:
    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if range_key == "today":
        return today_start
    if range_key == "7d":
        return today_start - timedelta(days=6)
    if range_key == "30d":
        return today_start - timedelta(days=29)
    return None  # "all"


@router.get("")
def get_customer_dashboard(
    range: str = Query(default="7d", pattern="^(today|7d|30d|all)$"),
    page_id: Optional[uuid.UUID] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real, strictly workspace-scoped dashboard metrics, charts, and activity feed."""
    ws_id = current_user.workspace_id
    start_dt = _resolve_start_dt(range)
    now = datetime.now(timezone.utc)

    # Validate page ownership if filtered by page_id
    if page_id is not None:
        owned_page = db.scalar(
            select(FacebookPage.id).where(
                FacebookPage.id == page_id,
                FacebookPage.workspace_id == ws_id,
            )
        )
        if owned_page is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Facebook Page not found in your workspace.",
            )

    # 1. Workspace Pages (small set; needed for selector + strict readiness check)
    pages_stmt = (
        select(FacebookPage)
        .where(FacebookPage.workspace_id == ws_id)
        .order_by(FacebookPage.created_at.desc())
    )
    all_pages = db.scalars(pages_stmt).all()
    scoped_pages = [p for p in all_pages if page_id is None or p.id == page_id]

    connected_pages = 0
    active_automations = 0
    messenger_connected = False
    for p in scoped_pages:
        is_truly_connected = bool(
            p.is_connected
            and p.connection_status == "connected"
            and p.token_is_valid is not False
            and p.encrypted_page_access_token
        )
        if is_truly_connected:
            connected_pages += 1
        ready, _blockers = check_page_automation_readiness(p)
        if is_truly_connected and p.automation_enabled and ready:
            active_automations += 1
        ms_ready, _ms_blockers = check_page_messenger_readiness(p)
        if is_truly_connected and ms_ready:
            messenger_connected = True

    # 2. Aggregated Comment Metrics (single SQL query)
    comment_filters = [Comment.workspace_id == ws_id]
    if page_id is not None:
        comment_filters.append(Comment.facebook_page_id == page_id)
    if start_dt is not None:
        comment_filters.append(Comment.created_at >= start_dt)

    c_agg = db.execute(
        select(
            func.count(Comment.id).label("total_comments"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Comment.reply_status == "replied")
                            & (Comment.meta_reply_id.is_not(None)),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("successful_replies"),
            func.coalesce(
                func.sum(case((Comment.reply_status == "failed", 1), else_=0)),
                0,
            ).label("failed_replies"),
            func.coalesce(
                func.sum(
                    case(
                        (Comment.reply_status.in_(["pending", "processing"]), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("pending_comments"),
            func.coalesce(
                func.sum(case((Comment.reply_status == "skipped", 1), else_=0)),
                0,
            ).label("skipped_comments"),
        ).where(*comment_filters)
    ).one()

    total_comments = int(c_agg.total_comments or 0)
    successful_replies = int(c_agg.successful_replies or 0)
    failed_replies = int(c_agg.failed_replies or 0)
    pending_comments = int(c_agg.pending_comments or 0)
    skipped_comments = int(c_agg.skipped_comments or 0)

    attempts = successful_replies + failed_replies
    reply_success_rate = round((successful_replies / attempts) * 100, 1) if attempts > 0 else 0.0

    # 3. Messenger Messages count (0 when integration not yet active)
    msg_stmt = select(func.count(MessengerMessage.id)).where(
        MessengerMessage.workspace_id == ws_id
    )
    if page_id is not None:
        msg_stmt = msg_stmt.join(
            MessengerConversation,
            MessengerConversation.id == MessengerMessage.conversation_id,
        ).where(MessengerConversation.facebook_page_id == page_id)
    if start_dt is not None:
        msg_stmt = msg_stmt.where(MessengerMessage.created_at >= start_dt)
    messenger_messages = int(db.scalar(msg_stmt) or 0)

    # 4. Daily comments & replies aggregation chart (real DB dates only, no fake points)
    day_col = func.date(Comment.created_at)
    daily_rows = db.execute(
        select(
            day_col.label("day"),
            func.count(Comment.id).label("comments"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Comment.reply_status == "replied")
                            & (Comment.meta_reply_id.is_not(None)),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("replied"),
            func.coalesce(
                func.sum(case((Comment.reply_status == "failed", 1), else_=0)),
                0,
            ).label("failed"),
        )
        .where(*comment_filters)
        .group_by(day_col)
        .order_by(day_col)
    ).all()

    comments_over_time = [
        {
            "date": str(r.day),
            "comments": int(r.comments or 0),
            "replied": int(r.replied or 0),
            "failed": int(r.failed or 0),
        }
        for r in daily_rows
    ]

    # 5. Page-wise comment volume aggregation
    vol_rows = db.execute(
        select(
            FacebookPage.id.label("page_id"),
            FacebookPage.name.label("page_name"),
            func.count(Comment.id).label("comments"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (Comment.reply_status == "replied")
                            & (Comment.meta_reply_id.is_not(None)),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("replied"),
            func.coalesce(
                func.sum(case((Comment.reply_status == "failed", 1), else_=0)),
                0,
            ).label("failed"),
        )
        .join(Comment, Comment.facebook_page_id == FacebookPage.id)
        .where(*comment_filters)
        .group_by(FacebookPage.id, FacebookPage.name)
        .order_by(func.count(Comment.id).desc())
        .limit(10)
    ).all()

    page_volume = [
        {
            "page_id": str(r.page_id),
            "page_name": r.page_name,
            "comments": int(r.comments or 0),
            "replied": int(r.replied or 0),
            "failed": int(r.failed or 0),
        }
        for r in vol_rows
    ]

    # 6. Recent Activity Feed from real records (never fabricated)
    activities: list[dict[str, Any]] = []

    for p in scoped_pages[:10]:
        ts = p.updated_at or p.connected_at or p.created_at
        ts_iso = ts.isoformat() if ts else None
        if not p.is_connected or p.connection_status == "disconnected":
            activities.append(
                {
                    "id": f"page-disc-{p.id}",
                    "type": "page_disconnected",
                    "title": f"Page disconnected: {p.name}",
                    "detail": "Facebook Page access token removed.",
                    "status": "disconnected",
                    "timestamp": ts_iso,
                }
            )
        elif p.connection_status in {"needs_reauthorization", "expired"}:
            activities.append(
                {
                    "id": f"page-reauth-{p.id}",
                    "type": "token_reauth",
                    "title": f"Reauthorization required: {p.name}",
                    "detail": p.last_error or "Reconnect Facebook to restore access.",
                    "status": "needs_reauthorization",
                    "timestamp": ts_iso,
                }
            )
        elif p.connected_at is not None:
            activities.append(
                {
                    "id": f"page-conn-{p.id}",
                    "type": "page_connected",
                    "title": f"Page connected: {p.name}",
                    "detail": (
                        "Automation enabled"
                        if p.automation_enabled
                        else "Automation paused"
                    ),
                    "status": "connected",
                    "timestamp": (p.connected_at or ts).isoformat(),
                }
            )

    recent_comments = db.execute(
        select(Comment, FacebookPage.name.label("page_name"))
        .join(FacebookPage, FacebookPage.id == Comment.facebook_page_id)
        .where(*comment_filters)
        .order_by(Comment.created_at.desc())
        .limit(10)
    ).all()

    for row in recent_comments:
        c = row.Comment
        ts = c.processed_at or c.received_at or c.created_at
        if c.reply_status == "replied":
            activities.append(
                {
                    "id": f"cmt-rep-{c.id}",
                    "type": "reply_sent",
                    "title": f"Auto reply sent on {row.page_name}",
                    "detail": c.reply_text or c.comment_text,
                    "status": "replied",
                    "timestamp": ts.isoformat() if ts else None,
                }
            )
        elif c.reply_status == "failed":
            activities.append(
                {
                    "id": f"cmt-fail-{c.id}",
                    "type": "reply_failed",
                    "title": f"Reply failed on {row.page_name}",
                    "detail": c.error_message or c.comment_text,
                    "status": "failed",
                    "timestamp": ts.isoformat() if ts else None,
                }
            )
        else:
            activities.append(
                {
                    "id": f"cmt-rcv-{c.id}",
                    "type": "comment_received",
                    "title": f"Comment received on {row.page_name}",
                    "detail": c.comment_text or "(No text)",
                    "status": c.reply_status,
                    "timestamp": ts.isoformat() if ts else None,
                }
            )

    activities.sort(key=lambda item: item.get("timestamp") or "", reverse=True)
    activities = activities[:12]

    return {
        "range": range,
        "page_id": str(page_id) if page_id else None,
        "updated_at": now.isoformat(),
        "messenger_connected": messenger_connected or messenger_messages > 0,
        "pages": [
            {
                "id": str(p.id),
                "name": p.name,
                "connection_status": p.connection_status,
                "is_connected": p.is_connected,
            }
            for p in all_pages
        ],
        "metrics": {
            "connected_pages": connected_pages,
            "total_comments": total_comments,
            "successful_replies": successful_replies,
            "failed_replies": failed_replies,
            "pending_comments": pending_comments,
            "skipped_comments": skipped_comments,
            "active_automations": active_automations,
            "messenger_messages": messenger_messages,
            "reply_success_rate": reply_success_rate,
            "reply_attempts": attempts,
        },
        "charts": {
            "comments_over_time": comments_over_time,
            "reply_outcomes": [
                {"name": "Successful", "value": successful_replies},
                {"name": "Failed", "value": failed_replies},
                {"name": "Pending", "value": pending_comments},
                {"name": "Skipped", "value": skipped_comments},
            ],
            "page_volume": page_volume,
        },
        "recent_activity": activities,
    }

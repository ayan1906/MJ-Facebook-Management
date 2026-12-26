from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.comment import Comment
from app.models.facebook_page import FacebookPage
from app.models.user import User
from app.services.comment_automation_service import (
    retry_failed_comment,
    send_manual_comment_reply,
    sync_comments_for_page,
)

router = APIRouter(prefix="/comments", tags=["comments"])


class ManualReplyRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


def _serialize_comment(row: Comment, page_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "facebook_page_id": str(row.facebook_page_id),
        "page_name": page_name,
        "fb_comment_id": row.fb_comment_id,
        "fb_post_id": row.fb_post_id,
        "parent_comment_id": row.parent_comment_id,
        "post_title": row.post_title,
        "sender_id": row.sender_id,
        "customer_name": row.customer_name,
        "comment_text": row.comment_text,
        "event_type": row.event_type,
        "comment_created_at": row.comment_created_at.isoformat()
        if row.comment_created_at
        else None,
        "received_at": row.received_at.isoformat() if row.received_at else row.created_at.isoformat(),
        "matched_rule_name": row.matched_rule_name,
        "reply_status": row.reply_status,
        "reply_mode": row.reply_mode,
        "ai_provider": row.ai_provider,
        "ai_model": row.ai_model,
        "reply_text": row.reply_text,
        "meta_reply_id": row.meta_reply_id,
        "private_reply_status": row.private_reply_status,
        "private_reply_error": row.private_reply_error,
        "error_message": row.error_message,
        "retry_count": row.retry_count,
        "processed_at": row.processed_at.isoformat() if row.processed_at else None,
        "is_deleted": row.is_deleted,
    }


@router.get("")
def list_comments(
    page_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace-scoped Facebook comments with server-side filters and pagination."""
    stmt = (
        select(
            Comment,
            FacebookPage.name.label("page_name"),
            func.count(Comment.id).over().label("total_count"),
        )
        .join(FacebookPage, FacebookPage.id == Comment.facebook_page_id)
        .where(Comment.workspace_id == current_user.workspace_id)
    )
    if page_id is not None:
        stmt = stmt.where(Comment.facebook_page_id == page_id)
    if status_filter and status_filter != "all":
        stmt = stmt.where(Comment.reply_status == status_filter)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Comment.customer_name.ilike(term),
                Comment.comment_text.ilike(term),
                Comment.fb_post_id.ilike(term),
            )
        )

    rows = db.execute(
        stmt.order_by(Comment.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    total = int(rows[0].total_count) if rows else 0
    return {
        "items": [_serialize_comment(r.Comment, r.page_name) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/sync")
def sync_workspace_comments(
    page_id: Optional[uuid.UUID] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch real recent comments from connected Facebook Pages via Graph API and process rules."""
    stmt = select(FacebookPage).where(
        FacebookPage.workspace_id == current_user.workspace_id,
        FacebookPage.is_connected.is_(True),
    )
    if page_id is not None:
        stmt = stmt.where(FacebookPage.id == page_id)

    pages = db.scalars(stmt).all()
    if page_id is not None and not pages:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connected Facebook Page not found in your workspace.",
        )

    settings = get_settings()
    totals = {"fetched": 0, "new_comments": 0, "replied": 0, "skipped": 0, "failed": 0}
    results = []
    for p in pages:
        res = sync_comments_for_page(
            db,
            p,
            post_limit=settings.meta_comment_sync_post_limit,
            comment_limit=settings.meta_comment_sync_comment_limit,
        )
        results.append(res)
        for k in totals:
            totals[k] += int(res.get(k) or 0)

    return {**totals, "pages": results}


@router.post("/{comment_id}/reply")
def manual_reply_comment(
    comment_id: uuid.UUID,
    payload: ManualReplyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Send a manual reply to a Facebook comment via the official Graph API."""
    comment = db.scalar(select(Comment).where(Comment.id == comment_id))
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found.")
    if comment.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this comment.",
        )

    fb_page = db.scalar(select(FacebookPage).where(FacebookPage.id == comment.facebook_page_id))
    if fb_page is None or fb_page.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")

    try:
        updated = send_manual_comment_reply(db, fb_page, comment, payload.message)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if updated.reply_status == "failed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=updated.error_message or "Failed to send reply to Facebook.",
        )

    return _serialize_comment(updated, fb_page.name)


@router.post("/{comment_id}/retry")
def retry_comment(
    comment_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retry processing a failed comment reply."""
    comment = db.scalar(select(Comment).where(Comment.id == comment_id))
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found.")
    if comment.workspace_id != current_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this comment.",
        )

    fb_page = db.scalar(select(FacebookPage).where(FacebookPage.id == comment.facebook_page_id))
    if fb_page is None or fb_page.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")

    try:
        updated = retry_failed_comment(db, fb_page, comment)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return _serialize_comment(updated, fb_page.name)

from datetime import datetime
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.scheduled_post import SCHEDULED_POST_STATUSES, ScheduledPost
from app.models.user import User
from app.models.workspace import Workspace
from app.services.subscription_service import ensure_utc
from app.services.usage_service import (
    SubscriptionLimitExceededError,
    enforce_usage_limit,
    increment_usage,
)

router = APIRouter(prefix="/scheduled-posts", tags=["scheduled-posts"])

CREATE_ALLOWED_STATUSES = ("draft", "scheduled")


class ScheduledPostCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=160)
    content: str = Field(min_length=1, max_length=5000)
    media_url: Optional[str] = Field(default=None, max_length=500)
    facebook_page_id: Optional[uuid.UUID] = None
    scheduled_for: datetime
    status: str = Field(default="scheduled", max_length=24)


class ScheduledPostUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=160)
    content: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    media_url: Optional[str] = Field(default=None, max_length=500)
    facebook_page_id: Optional[uuid.UUID] = None
    scheduled_for: Optional[datetime] = None
    status: Optional[str] = Field(default=None, max_length=24)


def _validate_media_url(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    if not (lower.startswith("https://") or lower.startswith("http://")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="media_url must start with http:// or https://.",
        )
    return cleaned


def _verify_page_ownership(
    db: Session,
    workspace_id: uuid.UUID,
    facebook_page_id: Optional[uuid.UUID],
) -> Optional[FacebookPage]:
    if facebook_page_id is None:
        return None
    page = db.scalar(
        select(FacebookPage).where(
            FacebookPage.id == facebook_page_id,
            FacebookPage.workspace_id == workspace_id,
        )
    )
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Selected Facebook Page does not belong to your workspace.",
        )
    return page


def _serialize_scheduled_post(post: ScheduledPost) -> dict[str, Any]:
    return {
        "id": str(post.id),
        "workspace_id": str(post.workspace_id),
        "facebook_page_id": str(post.facebook_page_id) if post.facebook_page_id else None,
        "page_name": post.facebook_page.name if post.facebook_page is not None else None,
        "created_by_user_id": str(post.created_by_user_id) if post.created_by_user_id else None,
        "title": post.title,
        "content": post.content,
        "media_url": post.media_url,
        "scheduled_for": ensure_utc(post.scheduled_for).isoformat() if post.scheduled_for else None,
        "status": post.status,
        "error_message": post.error_message,
        "published_at": ensure_utc(post.published_at).isoformat() if post.published_at else None,
        "created_at": ensure_utc(post.created_at).isoformat() if post.created_at else None,
        "updated_at": ensure_utc(post.updated_at).isoformat() if post.updated_at else None,
    }


@router.get("")
def list_scheduled_posts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    facebook_page_id: Optional[uuid.UUID] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List scheduled posts strictly scoped to the authenticated workspace."""
    stmt = (
        select(ScheduledPost)
        .options(joinedload(ScheduledPost.facebook_page))
        .where(ScheduledPost.workspace_id == current_user.workspace_id)
    )
    if status_filter and status_filter.strip().lower() != "all":
        st = status_filter.strip().lower()
        if st not in SCHEDULED_POST_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status filter. Use one of: {', '.join(SCHEDULED_POST_STATUSES)}.",
            )
        stmt = stmt.where(ScheduledPost.status == st)
    if facebook_page_id is not None:
        stmt = stmt.where(ScheduledPost.facebook_page_id == facebook_page_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                ScheduledPost.title.ilike(term),
                ScheduledPost.content.ilike(term),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(ScheduledPost.scheduled_for.asc(), ScheduledPost.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [_serialize_scheduled_post(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{post_id}")
def get_scheduled_post(
    post_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return one scheduled post strictly scoped to the authenticated workspace."""
    post = db.scalar(
        select(ScheduledPost)
        .options(joinedload(ScheduledPost.facebook_page))
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == current_user.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )
    return _serialize_scheduled_post(post)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_scheduled_post(
    payload: ScheduledPostCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a scheduled post, atomically enforcing MONTHLY_POST_LIMIT_REACHED."""
    post_status = (payload.status or "scheduled").strip().lower()
    if post_status not in CREATE_ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Initial status must be 'draft' or 'scheduled'.",
        )
    cleaned_content = payload.content.strip()
    if not cleaned_content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Post content is required.",
        )
    cleaned_title = (payload.title or "").strip() or None
    cleaned_media = _validate_media_url(payload.media_url)

    page = _verify_page_ownership(db, current_user.workspace_id, payload.facebook_page_id)

    # Serialize concurrent scheduled-post creation per workspace on PostgreSQL.
    db.scalar(
        select(Workspace.id)
        .where(Workspace.id == current_user.workspace_id)
        .with_for_update()
    )

    try:
        enforce_usage_limit(db, current_user.workspace_id, "scheduled_posts", increment=1)
    except SubscriptionLimitExceededError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.to_payload(),
        ) from exc

    post = ScheduledPost(
        workspace_id=current_user.workspace_id,
        facebook_page_id=page.id if page is not None else None,
        created_by_user_id=current_user.id,
        title=cleaned_title,
        content=cleaned_content,
        media_url=cleaned_media,
        scheduled_for=ensure_utc(payload.scheduled_for),
        status=post_status,
    )
    db.add(post)
    db.flush()

    # Atomically consume monthly scheduled_posts quota in the exact same transaction.
    increment_usage(db, current_user.workspace_id, "scheduled_posts", amount=1, commit=False)
    db.commit()
    db.refresh(post)
    if page is not None:
        post.facebook_page = page
    return _serialize_scheduled_post(post)


@router.patch("/{post_id}")
def update_scheduled_post(
    post_id: uuid.UUID,
    payload: ScheduledPostUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Edit an existing scheduled post (allowed even when at the monthly quota limit)."""
    post = db.scalar(
        select(ScheduledPost)
        .options(joinedload(ScheduledPost.facebook_page))
        .where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == current_user.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )

    fields = payload.model_fields_set
    if "facebook_page_id" in fields:
        page = _verify_page_ownership(db, current_user.workspace_id, payload.facebook_page_id)
        post.facebook_page_id = page.id if page is not None else None
        post.facebook_page = page
    if "title" in fields:
        post.title = (payload.title or "").strip() or None
    if "content" in fields and payload.content is not None:
        cleaned_content = payload.content.strip()
        if not cleaned_content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Post content cannot be empty.",
            )
        post.content = cleaned_content
    if "media_url" in fields:
        post.media_url = _validate_media_url(payload.media_url)
    if "scheduled_for" in fields and payload.scheduled_for is not None:
        post.scheduled_for = ensure_utc(payload.scheduled_for)
    if "status" in fields and payload.status is not None:
        next_status = payload.status.strip().lower()
        if next_status not in SCHEDULED_POST_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status. Use one of: {', '.join(SCHEDULED_POST_STATUSES)}.",
            )
        post.status = next_status

    db.commit()
    db.refresh(post)
    return _serialize_scheduled_post(post)


@router.delete("/{post_id}")
def delete_scheduled_post(
    post_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete an existing scheduled post (allowed even when at the monthly quota limit)."""
    post = db.scalar(
        select(ScheduledPost).where(
            ScheduledPost.id == post_id,
            ScheduledPost.workspace_id == current_user.workspace_id,
        )
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Scheduled post not found.",
        )
    db.delete(post)
    db.commit()
    return {"deleted": True, "id": str(post_id)}

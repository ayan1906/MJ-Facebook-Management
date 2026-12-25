from datetime import datetime, timezone
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.announcement import Announcement
from app.models.user import User
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/announcements", tags=["admin-announcements"])


class AnnouncementCreate(BaseModel):
    title: str
    body: str
    is_published: bool = False


class AnnouncementUpdate(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    is_published: Optional[bool] = None


@router.get("")
def list_announcements(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List all announcements (published and drafts) for Super Admin."""
    rows = db.scalars(select(Announcement).order_by(Announcement.created_at.desc())).all()
    return {
        "items": [
            {
                "id": str(a.id),
                "title": a.title,
                "body": a.body,
                "is_published": a.is_published,
                "published_at": a.published_at.isoformat() if a.published_at else None,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_announcement(
    payload: AnnouncementCreate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a platform announcement."""
    now = datetime.now(timezone.utc)
    ann = Announcement(
        title=payload.title.strip(),
        body=payload.body.strip(),
        is_published=payload.is_published,
        published_at=now if payload.is_published else None,
        created_by_id=admin_user.id,
    )
    db.add(ann)
    db.flush()
    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="create_announcement",
        target_type="announcement",
        target_id=str(ann.id),
        result="success",
        metadata={"is_published": ann.is_published},
    )
    db.commit()
    return {"id": str(ann.id), "title": ann.title, "is_published": ann.is_published}


@router.patch("/{announcement_id}")
def update_announcement(
    announcement_id: uuid.UUID,
    payload: AnnouncementUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Edit, publish, or unpublish an announcement."""
    ann = db.scalar(select(Announcement).where(Announcement.id == announcement_id))
    if ann is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Announcement not found.")

    if payload.title is not None:
        ann.title = payload.title.strip()
    if payload.body is not None:
        ann.body = payload.body.strip()
    if payload.is_published is not None:
        ann.is_published = payload.is_published
        ann.published_at = datetime.now(timezone.utc) if payload.is_published else None

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="update_announcement",
        target_type="announcement",
        target_id=str(ann.id),
        result="success",
        metadata={"is_published": ann.is_published},
    )
    db.commit()
    return {"id": str(ann.id), "title": ann.title, "is_published": ann.is_published}

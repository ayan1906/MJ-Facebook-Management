from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.announcement import Announcement
from app.models.user import User

router = APIRouter(prefix="/announcements", tags=["announcements"])


@router.get("")
def list_published_announcements(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return published platform announcements for authenticated customer dashboards."""
    rows = db.scalars(
        select(Announcement)
        .where(Announcement.is_published.is_(True))
        .order_by(Announcement.published_at.desc(), Announcement.created_at.desc())
        .limit(5)
    ).all()
    return {
        "items": [
            {
                "id": str(a.id),
                "title": a.title,
                "body": a.body,
                "published_at": a.published_at.isoformat() if a.published_at else None,
            }
            for a in rows
        ]
    }

from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.user import User
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/automations", tags=["admin-automations"])


class AutomationActionRequest(BaseModel):
    action: str


@router.get("")
def get_automations_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return global automation counts, page states, and recent failure logs."""
    total_automations = db.scalar(select(func.count(FacebookPage.id))) or 0
    active_automations = (
        db.scalar(
            select(func.count(FacebookPage.id)).where(
                FacebookPage.is_connected.is_(True),
                FacebookPage.automation_enabled.is_(True),
            )
        )
        or 0
    )
    paused_automations = (
        db.scalar(
            select(func.count(FacebookPage.id)).where(
                FacebookPage.is_connected.is_(True),
                FacebookPage.automation_enabled.is_(False),
            )
        )
        or 0
    )
    failed_count = (
        db.scalar(select(func.count(ReplyLog.id)).where(ReplyLog.status == "failed")) or 0
    )
    messages_processed = (
        db.scalar(select(func.count(ReplyLog.id)).where(func.lower(ReplyLog.platform) == "messenger")) or 0
    )
    comments_processed = (
        db.scalar(select(func.count(ReplyLog.id)).where(func.lower(ReplyLog.platform) == "comment")) or 0
    )

    pages = (
        db.scalars(
            select(FacebookPage)
            .options(joinedload(FacebookPage.workspace))
            .order_by(FacebookPage.created_at.desc())
            .limit(50)
        )
        .unique()
        .all()
    )

    recent_errors = db.scalars(
        select(ReplyLog)
        .where(ReplyLog.status == "failed")
        .order_by(ReplyLog.created_at.desc())
        .limit(20)
    ).all()

    return {
        "summary": {
            "total_automations": int(total_automations),
            "active_automations": int(active_automations),
            "paused_automations": int(paused_automations),
            "failed_automations": int(failed_count),
            "messages_processed": int(messages_processed),
            "comments_processed": int(comments_processed),
        },
        "items": [
            {
                "id": str(p.id),
                "page_name": p.name,
                "fb_page_id": p.fb_page_id,
                "workspace_name": p.workspace.name if p.workspace else None,
                "is_connected": p.is_connected,
                "automation_enabled": p.automation_enabled,
                "status": "disabled"
                if not p.is_connected
                else ("active" if p.automation_enabled else "paused"),
            }
            for p in pages
        ],
        "recent_errors": [
            {
                "id": str(err.id),
                "platform": err.platform,
                "error_message": err.error_message or "Delivery failed",
                "created_at": err.created_at.isoformat(),
            }
            for err in recent_errors
        ],
    }


@router.post("/{page_id}/action")
def control_automation(
    page_id: uuid.UUID,
    payload: AutomationActionRequest,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Pause, resume, or disable automation on a page with audit logging."""
    if payload.action not in {"pause", "resume", "disable"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Action must be 'pause', 'resume', or 'disable'.",
        )

    fb_page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if fb_page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation target not found.")

    if payload.action == "pause":
        fb_page.automation_enabled = False
    elif payload.action == "resume":
        fb_page.is_connected = True
        fb_page.automation_enabled = True
    elif payload.action == "disable":
        fb_page.is_connected = False
        fb_page.automation_enabled = False

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type=f"{payload.action}_automation",
        target_type="facebook_page",
        target_id=str(fb_page.id),
        result="success",
        metadata={"page_name": fb_page.name, "action": payload.action},
    )
    db.commit()

    return {
        "id": str(fb_page.id),
        "is_connected": fb_page.is_connected,
        "automation_enabled": fb_page.automation_enabled,
        "confirmed": True,
    }

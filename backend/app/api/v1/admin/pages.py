from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.user import User
from app.models.workspace import Workspace
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/pages", tags=["admin-pages"])


class PageAutomationUpdate(BaseModel):
    automation_enabled: bool


@router.get("")
def list_pages(
    search: Optional[str] = None,
    connected: Optional[bool] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List connected Facebook Pages with batched owner lookup (no N+1 queries)."""
    stmt = (
        select(
            FacebookPage.id,
            FacebookPage.name,
            FacebookPage.fb_page_id,
            FacebookPage.category,
            FacebookPage.workspace_id,
            FacebookPage.is_connected,
            FacebookPage.connection_status,
            FacebookPage.automation_enabled,
            FacebookPage.last_synced_at,
            FacebookPage.last_error,
            FacebookPage.created_at,
            Workspace.name.label("workspace_name"),
            func.count(FacebookPage.id).over().label("total_count"),
        )
        .outerjoin(Workspace, Workspace.id == FacebookPage.workspace_id)
    )
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(FacebookPage.name.ilike(term), FacebookPage.fb_page_id.ilike(term))
        )
    if connected is not None:
        stmt = stmt.where(FacebookPage.is_connected.is_(connected))

    rows = db.execute(
        stmt.order_by(FacebookPage.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    if not rows:
        return {"items": [], "total": 0, "page": page, "page_size": page_size}

    total = int(rows[0].total_count)
    ws_ids = list({r.workspace_id for r in rows})
    owner_rows = db.execute(
        select(User.workspace_id, func.min(User.email).label("owner_email"))
        .where(User.workspace_id.in_(ws_ids))
        .group_by(User.workspace_id)
    ).all()
    owner_map = {r.workspace_id: r.owner_email for r in owner_rows}

    items = [
        {
            "id": str(p.id),
            "name": p.name,
            "fb_page_id": p.fb_page_id,
            "category": p.category,
            "workspace_id": str(p.workspace_id),
            "workspace_name": p.workspace_name,
            "owner_email": owner_map.get(p.workspace_id),
            "is_connected": p.is_connected,
            "connection_status": p.connection_status,
            "automation_enabled": p.automation_enabled,
            "last_synced_at": p.last_synced_at.isoformat() if p.last_synced_at else None,
            "last_error": p.last_error,
            "created_at": p.created_at.isoformat(),
        }
        for p in rows
    ]

    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.patch("/{page_id}/automation")
def toggle_page_automation(
    page_id: uuid.UUID,
    payload: PageAutomationUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Pause or resume automation for a Facebook Page."""
    fb_page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if fb_page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")

    fb_page.automation_enabled = payload.automation_enabled
    action_type = "resume_automation" if payload.automation_enabled else "pause_automation"
    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type=action_type,
        target_type="facebook_page",
        target_id=str(fb_page.id),
        result="success",
        metadata={"page_name": fb_page.name, "automation_enabled": fb_page.automation_enabled},
    )
    db.commit()

    return {"id": str(fb_page.id), "automation_enabled": fb_page.automation_enabled}


@router.patch("/{page_id}/disconnect")
def disconnect_page(
    page_id: uuid.UUID,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Disable an unhealthy Facebook Page connection."""
    fb_page = db.scalar(select(FacebookPage).where(FacebookPage.id == page_id))
    if fb_page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facebook Page not found.")

    fb_page.is_connected = False
    fb_page.automation_enabled = False
    fb_page.connection_status = "disconnected"
    fb_page.encrypted_page_access_token = None
    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="disable_page_connection",
        target_type="facebook_page",
        target_id=str(fb_page.id),
        result="success",
        metadata={"page_name": fb_page.name},
    )
    db.commit()

    return {
        "id": str(fb_page.id),
        "is_connected": fb_page.is_connected,
        "automation_enabled": fb_page.automation_enabled,
    }

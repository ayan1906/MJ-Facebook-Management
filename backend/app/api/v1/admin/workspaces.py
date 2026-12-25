from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.facebook_page import FacebookPage
from app.models.reply_log import ReplyLog
from app.models.user import User
from app.models.workspace import Workspace
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/workspaces", tags=["admin-workspaces"])


class WorkspaceStatusUpdate(BaseModel):
    status: str


@router.get("")
def list_workspaces(
    search: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspaces using batched queries (no N+1 per-row queries)."""
    stmt = select(
        Workspace.id,
        Workspace.name,
        Workspace.status,
        Workspace.created_at,
        func.count(Workspace.id).over().label("total_count"),
    )
    if search:
        stmt = stmt.where(Workspace.name.ilike(f"%{search.strip()}%"))
    if status_filter and status_filter != "all":
        stmt = stmt.where(Workspace.status == status_filter)

    rows = db.execute(
        stmt.order_by(Workspace.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    if not rows:
        return {"items": [], "total": 0, "page": page, "page_size": page_size}

    total = int(rows[0].total_count)
    ws_ids = [r.id for r in rows]

    user_agg = db.execute(
        select(
            User.workspace_id,
            func.min(User.email).label("owner_email"),
            func.count(User.id).label("member_count"),
        )
        .where(User.workspace_id.in_(ws_ids))
        .group_by(User.workspace_id)
    ).all()
    user_map = {r.workspace_id: r for r in user_agg}

    page_agg = db.execute(
        select(
            FacebookPage.workspace_id,
            func.count(FacebookPage.id).label("connected_pages"),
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
            ).label("active_automations"),
        )
        .where(FacebookPage.workspace_id.in_(ws_ids))
        .group_by(FacebookPage.workspace_id)
    ).all()
    page_map = {r.workspace_id: r for r in page_agg}

    items = []
    for ws in rows:
        u_info = user_map.get(ws.id)
        p_info = page_map.get(ws.id)
        items.append(
            {
                "id": str(ws.id),
                "name": ws.name,
                "status": ws.status,
                "owner_email": u_info.owner_email if u_info else None,
                "member_count": int(u_info.member_count) if u_info else 0,
                "connected_pages": int(p_info.connected_pages) if p_info else 0,
                "active_automations": int(p_info.active_automations) if p_info else 0,
                "created_at": ws.created_at.isoformat(),
            }
        )

    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/{workspace_id}")
def get_workspace_detail(workspace_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect workspace users, pages, and usage counts."""
    ws = db.scalar(select(Workspace).where(Workspace.id == workspace_id))
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    members = db.scalars(select(User).where(User.workspace_id == ws.id)).all()
    pages = db.scalars(select(FacebookPage).where(FacebookPage.workspace_id == ws.id)).all()
    total_replies = (
        db.scalar(select(func.count(ReplyLog.id)).where(ReplyLog.workspace_id == ws.id)) or 0
    )

    return {
        "workspace": {
            "id": str(ws.id),
            "name": ws.name,
            "slug": ws.slug,
            "status": ws.status,
            "created_at": ws.created_at.isoformat(),
        },
        "members": [
            {"id": str(m.id), "email": m.email, "role": m.role, "status": m.status}
            for m in members
        ],
        "pages": [
            {
                "id": str(p.id),
                "name": p.name,
                "fb_page_id": p.fb_page_id,
                "is_connected": p.is_connected,
                "automation_enabled": p.automation_enabled,
            }
            for p in pages
        ],
        "usage": {"total_replies_logged": int(total_replies)},
    }


@router.patch("/{workspace_id}/status")
def update_workspace_status(
    workspace_id: uuid.UUID,
    payload: WorkspaceStatusUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Activate or suspend a workspace without deleting customer data."""
    if payload.status not in {"active", "suspended"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status must be 'active' or 'suspended'.",
        )

    ws = db.scalar(select(Workspace).where(Workspace.id == workspace_id))
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    if ws.id == admin_user.workspace_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot suspend the platform admin workspace.",
        )

    ws.status = payload.status
    action_type = "suspend_workspace" if payload.status == "suspended" else "reactivate_workspace"
    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type=action_type,
        target_type="workspace",
        target_id=str(ws.id),
        result="success",
        metadata={"name": ws.name, "new_status": payload.status},
    )
    db.commit()

    return {"id": str(ws.id), "status": ws.status}

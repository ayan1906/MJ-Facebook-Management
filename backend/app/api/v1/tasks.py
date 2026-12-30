from datetime import date, datetime, timezone
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_OWNER,
    WorkspaceRoleContext,
    require_workspace_role,
)
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.team import WorkspaceMembership
from app.models.user import User
from app.models.workspace_task import TASK_PRIORITIES, TASK_STATUSES, WorkspaceTask
from app.services.subscription_service import ensure_utc

router = APIRouter(prefix="/tasks", tags=["tasks"])
require_task_editor = require_workspace_role(ROLE_OWNER, ROLE_ADMIN, ROLE_MODERATOR)


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    status: str = Field(default="todo", max_length=24)
    priority: str = Field(default="medium", max_length=16)
    assignee_user_id: Optional[uuid.UUID] = None
    related_customer: Optional[str] = Field(default=None, max_length=160)
    due_date: Optional[date] = None


class TaskUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[str] = Field(default=None, max_length=24)
    priority: Optional[str] = Field(default=None, max_length=16)
    assignee_user_id: Optional[uuid.UUID] = None
    related_customer: Optional[str] = Field(default=None, max_length=160)
    due_date: Optional[date] = None


def _verify_assignee_in_workspace(
    db: Session,
    workspace_id: uuid.UUID,
    assignee_user_id: Optional[uuid.UUID],
) -> Optional[User]:
    if assignee_user_id is None:
        return None
    user = db.scalar(select(User).where(User.id == assignee_user_id, User.is_active.is_(True)))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected assignee was not found.",
        )
    if user.workspace_id == workspace_id:
        return user
    membership = db.scalar(
        select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_id == workspace_id,
            WorkspaceMembership.user_id == assignee_user_id,
            WorkspaceMembership.status == "active",
        )
    )
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Assignee does not belong to this workspace.",
        )
    return user


def _serialize_task(task: WorkspaceTask) -> dict[str, Any]:
    assignee = task.assignee
    creator = task.created_by
    return {
        "id": str(task.id),
        "workspace_id": str(task.workspace_id),
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "priority": task.priority,
        "assignee_user_id": str(task.assignee_user_id) if task.assignee_user_id else None,
        "assignee_name": (assignee.full_name or assignee.email) if assignee is not None else None,
        "assignee_email": assignee.email if assignee is not None else None,
        "created_by_user_id": str(task.created_by_user_id) if task.created_by_user_id else None,
        "created_by_name": (creator.full_name or creator.email) if creator is not None else None,
        "related_customer": task.related_customer,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "completed_at": ensure_utc(task.completed_at).isoformat() if task.completed_at else None,
        "created_at": ensure_utc(task.created_at).isoformat() if task.created_at else None,
        "updated_at": ensure_utc(task.updated_at).isoformat() if task.updated_at else None,
    }


@router.get("")
def list_tasks(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    priority_filter: Optional[str] = Query(default=None, alias="priority"),
    assignee_user_id: Optional[uuid.UUID] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=120),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List tasks strictly scoped to the authenticated user's active workspace."""
    stmt = (
        select(WorkspaceTask)
        .options(joinedload(WorkspaceTask.assignee), joinedload(WorkspaceTask.created_by))
        .where(WorkspaceTask.workspace_id == current_user.workspace_id)
    )
    if status_filter and status_filter.strip().lower() != "all":
        st = status_filter.strip().lower()
        if st not in TASK_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status. Use one of: {', '.join(TASK_STATUSES)}.",
            )
        stmt = stmt.where(WorkspaceTask.status == st)
    if priority_filter and priority_filter.strip().lower() != "all":
        pr = priority_filter.strip().lower()
        if pr not in TASK_PRIORITIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid priority. Use one of: {', '.join(TASK_PRIORITIES)}.",
            )
        stmt = stmt.where(WorkspaceTask.priority == pr)
    if assignee_user_id is not None:
        stmt = stmt.where(WorkspaceTask.assignee_user_id == assignee_user_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                WorkspaceTask.title.ilike(term),
                WorkspaceTask.description.ilike(term),
                WorkspaceTask.related_customer.ilike(term),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(
                WorkspaceTask.due_date.asc().nullslast(),
                WorkspaceTask.created_at.desc(),
            ).limit(200)
        ).all()
    )
    return {"items": [_serialize_task(r) for r in rows], "total": total}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreateRequest,
    ctx: WorkspaceRoleContext = Depends(require_task_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a new workspace task."""
    cleaned_title = payload.title.strip()
    if not cleaned_title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Task title is required.")
    st = (payload.status or "todo").strip().lower()
    if st not in TASK_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status. Use one of: {', '.join(TASK_STATUSES)}.",
        )
    pr = (payload.priority or "medium").strip().lower()
    if pr not in TASK_PRIORITIES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid priority. Use one of: {', '.join(TASK_PRIORITIES)}.",
        )

    assignee = _verify_assignee_in_workspace(db, ctx.workspace_id, payload.assignee_user_id)
    task = WorkspaceTask(
        workspace_id=ctx.workspace_id,
        created_by_user_id=ctx.user_id,
        assignee_user_id=assignee.id if assignee is not None else None,
        title=cleaned_title,
        description=(payload.description or "").strip() or None,
        status=st,
        priority=pr,
        related_customer=(payload.related_customer or "").strip() or None,
        due_date=payload.due_date,
        completed_at=datetime.now(timezone.utc) if st == "completed" else None,
    )
    db.add(task)
    db.commit()
    task = db.scalar(
        select(WorkspaceTask)
        .options(joinedload(WorkspaceTask.assignee), joinedload(WorkspaceTask.created_by))
        .where(WorkspaceTask.id == task.id)
    )
    return _serialize_task(task)


@router.patch("/{task_id}")
def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdateRequest,
    ctx: WorkspaceRoleContext = Depends(require_task_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a workspace task (status, assignee, priority, due date, details)."""
    task = db.scalar(
        select(WorkspaceTask)
        .options(joinedload(WorkspaceTask.assignee), joinedload(WorkspaceTask.created_by))
        .where(
            WorkspaceTask.id == task_id,
            WorkspaceTask.workspace_id == ctx.workspace_id,
        )
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")

    fields = payload.model_fields_set
    if "title" in fields and payload.title is not None:
        cleaned_title = payload.title.strip()
        if not cleaned_title:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Task title cannot be empty.")
        task.title = cleaned_title
    if "description" in fields:
        task.description = (payload.description or "").strip() or None
    if "related_customer" in fields:
        task.related_customer = (payload.related_customer or "").strip() or None
    if "due_date" in fields:
        task.due_date = payload.due_date
    if "priority" in fields and payload.priority is not None:
        pr = payload.priority.strip().lower()
        if pr not in TASK_PRIORITIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid priority. Use one of: {', '.join(TASK_PRIORITIES)}.",
            )
        task.priority = pr
    if "assignee_user_id" in fields:
        assignee = _verify_assignee_in_workspace(db, ctx.workspace_id, payload.assignee_user_id)
        task.assignee_user_id = assignee.id if assignee is not None else None
        task.assignee = assignee
    if "status" in fields and payload.status is not None:
        st = payload.status.strip().lower()
        if st not in TASK_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status. Use one of: {', '.join(TASK_STATUSES)}.",
            )
        if st == "completed" and task.status != "completed":
            task.completed_at = datetime.now(timezone.utc)
        elif st != "completed":
            task.completed_at = None
        task.status = st

    db.commit()
    task = db.scalar(
        select(WorkspaceTask)
        .options(joinedload(WorkspaceTask.assignee), joinedload(WorkspaceTask.created_by))
        .where(WorkspaceTask.id == task.id)
    )
    return _serialize_task(task)


@router.delete("/{task_id}")
def delete_task(
    task_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_task_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a workspace task."""
    task = db.scalar(
        select(WorkspaceTask).where(
            WorkspaceTask.id == task_id,
            WorkspaceTask.workspace_id == ctx.workspace_id,
        )
    )
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    db.delete(task)
    db.commit()
    return {"deleted": True, "id": str(task_id)}

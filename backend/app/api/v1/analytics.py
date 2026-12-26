from datetime import date
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.security import ROLE_SUPER_ADMIN, get_current_user
from app.database.session import get_db
from app.models.user import User
from app.services.analytics_service import (
    AnalyticsValidationError,
    build_workspace_analytics,
    render_analytics_csv,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _require_customer_workspace(current_user: User) -> User:
    """Keep Main Admin strictly separated from customer workspace analytics."""
    if current_user.role == ROLE_SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace analytics are isolated to customer workspaces. Use /api/v1/admin/analytics for platform metrics.",
        )
    return current_user


@router.get("")
def get_workspace_analytics(
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    group_by: Optional[str] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return real, Asia/Dhaka, strictly workspace-scoped analytics & reports."""
    _require_customer_workspace(current_user)
    try:
        return build_workspace_analytics(
            db,
            workspace_id=current_user.workspace_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            group_by=group_by,
            page_id=page_id,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/export")
def export_workspace_analytics(
    format: str = Query(default="csv"),
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    group_by: Optional[str] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export workspace analytics as a formula-safe CSV file (PDF deferred)."""
    _require_customer_workspace(current_user)
    fmt = (format or "csv").strip().lower()
    if fmt == "pdf":
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="PDF export is not available yet because no server-side PDF engine is installed. Use format=csv.",
        )
    if fmt != "csv":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported export format. Use format=csv.",
        )

    try:
        report = build_workspace_analytics(
            db,
            workspace_id=current_user.workspace_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            group_by=group_by,
            page_id=page_id,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    csv_text = render_analytics_csv(report)
    f = report["filters"]
    filename = f"mj-analytics-{f['date_from']}_to_{f['date_to']}.csv"
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

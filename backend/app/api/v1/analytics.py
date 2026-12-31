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
    ALLOWED_EXPORT_SCOPES,
    AnalyticsValidationError,
    build_engagement_analytics,
    build_page_overview_analytics,
    build_post_detail_analytics,
    build_posts_analytics,
    build_top_posts_analytics,
    build_workspace_analytics,
    render_analytics_csv,
    render_full_analytics_csv,
    render_pages_analytics_csv,
    render_posts_analytics_csv,
    resolve_meta_analytics_window,
)
from app.services.meta_insights_service import get_workspace_page_and_post_analytics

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


@router.get("/pages")
def get_page_overview_analytics(
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return workspace-scoped per-Facebook-Page overview analytics from Meta."""
    _require_customer_workspace(current_user)
    try:
        return build_page_overview_analytics(
            db,
            workspace_id=current_user.workspace_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            page_id=page_id,
            refresh=refresh,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/posts/top")
def get_top_posts_analytics(
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    metric: Optional[str] = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return Top N best performing posts (excluding unavailable/None metrics)."""
    _require_customer_workspace(current_user)
    try:
        return build_top_posts_analytics(
            db,
            workspace_id=current_user.workspace_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            page_id=page_id,
            metric=metric,
            limit=limit,
            refresh=refresh,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/posts/{meta_post_id}")
def get_post_detail_analytics(
    meta_post_id: str,
    page_id: Optional[uuid.UUID] = Query(default=None),
    range_key: str = Query(default="90d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return detailed single-post analytics verified to belong to caller's workspace."""
    _require_customer_workspace(current_user)
    try:
        return build_post_detail_analytics(
            db,
            workspace_id=current_user.workspace_id,
            meta_post_id=meta_post_id,
            page_id=page_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            refresh=refresh,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/posts")
def get_posts_analytics(
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="published_at"),
    order: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return searchable, sortable, paginated published post analytics."""
    _require_customer_workspace(current_user)
    try:
        return build_posts_analytics(
            db,
            workspace_id=current_user.workspace_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            page_id=page_id,
            search=search,
            sort_by=sort,
            order=order,
            page=page,
            page_size=page_size,
            refresh=refresh,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/engagement")
def get_engagement_analytics(
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return daily post engagement trends and engagement rate without double counting."""
    _require_customer_workspace(current_user)
    try:
        return build_engagement_analytics(
            db,
            workspace_id=current_user.workspace_id,
            range_key=range_key,
            date_from=date_from,
            date_to=date_to,
            page_id=page_id,
            refresh=refresh,
        )
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/export")
def export_workspace_analytics(
    format: str = Query(default="csv"),
    scope: str = Query(default="workspace"),
    range_key: str = Query(default="7d", alias="range"),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    group_by: Optional[str] = Query(default=None),
    page_id: Optional[uuid.UUID] = Query(default=None),
    refresh: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export workspace, page, post, or full analytics as a formula-safe CSV file."""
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

    norm_scope = (scope or "workspace").strip().lower()
    if norm_scope not in ALLOWED_EXPORT_SCOPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported export scope '{scope}'. Use one of: {', '.join(ALLOWED_EXPORT_SCOPES)}.",
        )

    try:
        if norm_scope == "workspace":
            report = build_workspace_analytics(
                db,
                workspace_id=current_user.workspace_id,
                range_key=range_key,
                date_from=date_from,
                date_to=date_to,
                group_by=group_by,
                page_id=page_id,
            )
            csv_text = render_analytics_csv(report)
            f = report["filters"]
            filename = f"mj-analytics-{f['date_from']}_to_{f['date_to']}.csv"
        else:
            rk, start_date, end_date, prev_start_date, prev_end_date = resolve_meta_analytics_window(
                range_key=range_key,
                date_from=date_from,
                date_to=date_to,
            )
            page_bundle = get_workspace_page_and_post_analytics(
                db,
                current_user.workspace_id,
                page_id=page_id,
                start_date=start_date,
                end_date=end_date,
                prev_start_date=prev_start_date,
                prev_end_date=prev_end_date,
                force_refresh=refresh,
            )
            if norm_scope == "pages":
                csv_text = render_pages_analytics_csv(page_bundle, range_key=rk)
                filename = f"mj-page-analytics-{start_date.isoformat()}_to_{end_date.isoformat()}.csv"
            elif norm_scope == "posts":
                csv_text = render_posts_analytics_csv(page_bundle, range_key=rk)
                filename = f"mj-post-analytics-{start_date.isoformat()}_to_{end_date.isoformat()}.csv"
            else:
                report = build_workspace_analytics(
                    db,
                    workspace_id=current_user.workspace_id,
                    range_key=range_key,
                    date_from=date_from,
                    date_to=date_to,
                    group_by=group_by,
                    page_id=page_id,
                )
                csv_text = render_full_analytics_csv(report, page_bundle)
                filename = f"mj-full-analytics-{start_date.isoformat()}_to_{end_date.isoformat()}.csv"
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

from typing import Any

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.database.session import check_database_connection

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
def health_v1() -> dict[str, Any]:
    """Return service health and database connectivity status."""
    settings = get_settings()
    db_status = check_database_connection()
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
        "database": db_status,
    }


@router.get("/db")
def database_health() -> JSONResponse:
    """Explicitly check Supabase PostgreSQL database connectivity."""
    db_status = check_database_connection()
    http_status = (
        status.HTTP_200_OK
        if db_status["connected"]
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=http_status, content=db_status)

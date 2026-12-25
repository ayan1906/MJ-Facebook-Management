import time
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models.reply_log import ReplyLog

APP_START_TIME = time.monotonic()

router = APIRouter(prefix="/system", tags=["admin-system"])


@router.get("/health")
def get_system_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return real backend, database latency, and recent failed jobs (no secrets)."""
    settings = get_settings()
    uptime_seconds = int(time.monotonic() - APP_START_TIME)

    db_connected = False
    db_latency_ms = None
    db_detail = "Database connection verified."

    start = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        db_connected = True
        db_latency_ms = round((time.perf_counter() - start) * 1000, 2)
    except SQLAlchemyError:
        db_detail = "Database health check failed."

    failed_jobs = db.scalars(
        select(ReplyLog)
        .where(ReplyLog.status == "failed")
        .order_by(ReplyLog.created_at.desc())
        .limit(10)
    ).all()

    return {
        "backend": {
            "status": "ok",
            "service": settings.app_name,
            "environment": settings.app_env,
            "uptime_seconds": uptime_seconds,
        },
        "database": {
            "connected": db_connected,
            "latency_ms": db_latency_ms,
            "detail": db_detail,
        },
        "recent_failed_jobs": [
            {
                "id": str(job.id),
                "platform": job.platform,
                "error_message": job.error_message or "Reply delivery failed",
                "created_at": job.created_at.isoformat(),
            }
            for job in failed_jobs
        ],
    }

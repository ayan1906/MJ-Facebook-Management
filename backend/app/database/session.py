from typing import Any, Generator, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.database.base import Base

settings = get_settings()


def _normalize_database_url(url: str) -> str:
    """Ensure SQLAlchemy uses the psycopg v3 driver for PostgreSQL URLs."""
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        return cleaned.replace("postgres://", "postgresql+psycopg://", 1)
    if cleaned.startswith("postgresql://"):
        return cleaned.replace("postgresql://", "postgresql+psycopg://", 1)
    return cleaned


_database_url = _normalize_database_url(settings.database_url) if settings.is_database_configured else ""

_is_postgres = _database_url.startswith("postgresql")

engine = (
    create_engine(
        _database_url,
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=5,
        pool_recycle=300,
        pool_timeout=15,
        connect_args={"connect_timeout": 10} if _is_postgres else {},
    )
    if _database_url
    else None
)

SessionLocal: Optional[sessionmaker[Session]] = (
    sessionmaker(autocommit=False, autoflush=False, bind=engine)
    if engine is not None
    else None
)


def get_db() -> Generator[Session, None, None]:
    """Yield a database session when DATABASE_URL is configured."""
    if SessionLocal is None:
        raise RuntimeError("Database is not configured. Set DATABASE_URL in backend/.env.")

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_connection() -> dict[str, Any]:
    """Validate database configuration and test live connectivity with SELECT 1."""
    if engine is None:
        return {
            "configured": False,
            "connected": False,
            "detail": "DATABASE_URL is not configured in backend/.env.",
        }

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "configured": True,
            "connected": True,
            "detail": "Database connection verified.",
        }
    except SQLAlchemyError:
        return {
            "configured": True,
            "connected": False,
            "detail": "Database connection failed. Verify DATABASE_URL and network access.",
        }


__all__ = ["Base", "engine", "SessionLocal", "get_db", "check_database_connection"]

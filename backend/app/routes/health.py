"""Health-check endpoint verifying backend and SQLite readiness."""

from datetime import datetime, timezone
import logging
import sqlite3
from fastapi import APIRouter, HTTPException, status

from app.config import settings
from app.database import check_db_health
from app.models import DatabaseHealth, HealthResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Return live backend status and verify SQLite database availability."""
    try:
        db_info = check_db_health()
    except sqlite3.Error as exc:
        logger.exception("SQLite health check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Database health check failed: {exc}",
        ) from exc

    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        stage=settings.stage_label,
        environment=settings.app_env,
        database=DatabaseHealth(**db_info),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

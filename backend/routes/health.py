from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.config import settings
from backend.schemas import HealthResponse

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse}},
)
async def health_check(db: Session = Depends(get_db)):
    """
    Liveness/readiness probe.

    A Session object always exists, so its presence says nothing about
    the database. Run an actual round-trip and report "degraded" (503)
    when it fails. The backend stays up in fail-soft mode while the
    database recovers, but orchestrators and scripts can now tell the
    difference between "process is alive" and "the stack is healthy".
    """
    body = {
        "status": "ok",
        "version": settings.APP_VERSION,
        "database": "connected",
    }
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        body["status"] = "degraded"
        body["database"] = "disconnected"
        return JSONResponse(status_code=503, content=body)
    return body

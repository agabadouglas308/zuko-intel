from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.config import settings
from backend.schemas import HealthResponse

router = APIRouter()

@router.get("/health", response_model=HealthResponse)
async def health_check(db: Session = Depends(get_db)):
    db_status = "connected" if db else "disconnected"
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "database": db_status
    }

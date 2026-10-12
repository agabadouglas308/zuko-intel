"""
System API — deployment-level operational state.

Endpoints:
  GET /system/airgap       air-gap status and blocked-service counters
"""
from fastapi import APIRouter, Depends

from backend.models import User
from backend.routes.auth import get_current_user
from src.system.airgap import airgap

router = APIRouter()


@router.get("/system/airgap")
async def get_airgap_status(current_user: User = Depends(get_current_user)):
    """
    Return the live air-gap state: whether it is on, when it started,
    and per-service counters of how many external calls were blocked.
    """
    return airgap.snapshot()

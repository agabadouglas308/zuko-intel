"""
Reactive Planning API.

Endpoint that turns a perception event into a proposed governed mission.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional

from backend.database import get_db
from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.reactive_mission_proposer import (
    reactive_mission_proposer,
    ReactiveMissionProposerError,
)

router = APIRouter()


class ProposeRequest(BaseModel):
    event_id: str = Field(..., min_length=1, max_length=36)
    policy_name: str = "critical_infrastructure"
    context: Optional[Dict[str, Any]] = None
    default_vehicle_id: str = Field(..., min_length=1, max_length=64)
    default_standoff_m: float = Field(30.0, ge=5.0, le=200.0)
    default_loiter_s: int = Field(20, ge=1, le=600)
    default_cruise_alt: float = Field(25.0, ge=5.0, le=120.0)


@router.post("/reactive/propose")
async def propose_response(
    req: ProposeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        result = reactive_mission_proposer.propose(
            db=db,
            event_id=req.event_id,
            policy_name=req.policy_name,
            context=req.context,
            current_user=current_user,
            default_vehicle_id=req.default_vehicle_id,
            default_standoff_m=req.default_standoff_m,
            default_loiter_s=req.default_loiter_s,
            default_cruise_alt=req.default_cruise_alt,
        )
    except ReactiveMissionProposerError as e:
        raise HTTPException(400, str(e))
    return result


@router.get("/reactive/status")
async def watcher_status(current_user: User = Depends(get_current_user)):
    """Report the state of the perception watcher."""
    from backend.services.perception_watcher import perception_watcher
    return perception_watcher.status()

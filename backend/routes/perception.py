"""
Perception API.

Endpoints:
  POST   /perception/events             ingest a detection
  GET    /perception/events             list with filters + pagination
  GET    /perception/events/active      list active (new/tracking/escalated)
  GET    /perception/events/{id}        fetch one event
  PATCH  /perception/events/{id}/status transition lifecycle state
  PATCH  /perception/events/{id}/threat attach threat classification
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import Optional, Dict, Any, List

from backend.database import get_db
from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.perception_service import (
    perception_service,
    PerceptionServiceError,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class IngestRequest(BaseModel):
    sensor_id: str = Field(..., min_length=1, max_length=64)
    sensor_type: str = Field(..., pattern="^(camera|thermal|lidar|acoustic|radar|rf)$")
    object_class: str = Field(..., min_length=1, max_length=64)
    confidence: float = Field(..., ge=0.0, le=1.0)

    local_x: Optional[float] = None
    local_y: Optional[float] = None
    local_z: Optional[float] = None

    lat: Optional[float] = Field(None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(None, ge=-180.0, le=180.0)
    alt_msl: Optional[float] = None

    heading_deg: Optional[float] = Field(None, ge=0.0, lt=360.0)
    speed_mps: Optional[float] = Field(None, ge=0.0)

    details: Optional[Dict[str, Any]] = None
    vehicle_id: Optional[str] = None

    # Optional classification context. When present, the Understanding
    # service uses these keys to score the event. See
    # backend/services/understanding_service.py for the vocabulary.
    context: Optional[Dict[str, Any]] = None


class StatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(new|tracking|lost|resolved|dismissed|escalated)$")


class ThreatUpdate(BaseModel):
    threat_level: str = Field(..., pattern="^(unknown|benign|suspicious|hostile)$")
    threat_score: Optional[float] = Field(None, ge=0.0, le=1.0)




class LinkMissionRequest(BaseModel):
    mission_id: str = Field(..., min_length=1, max_length=36)

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/perception/events")
async def ingest_event(
    req: IngestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ingest a new detection from any sensor."""
    try:
        event = perception_service.ingest(
            db=db,
            sensor_id=req.sensor_id,
            sensor_type=req.sensor_type,
            object_class=req.object_class,
            confidence=req.confidence,
            local_x=req.local_x,
            local_y=req.local_y,
            local_z=req.local_z,
            lat=req.lat,
            lng=req.lng,
            alt_msl=req.alt_msl,
            heading_deg=req.heading_deg,
            speed_mps=req.speed_mps,
            details=req.details,
            vehicle_id=req.vehicle_id,
            context=req.context,
            created_by=current_user.username,
        )
        return perception_service.to_dict(event)
    except PerceptionServiceError as e:
        raise HTTPException(400, str(e))


@router.get("/perception/events")
async def list_events(
    status: Optional[str] = Query(None, pattern="^(new|tracking|lost|resolved|dismissed|escalated)$"),
    sensor_id: Optional[str] = None,
    sensor_type: Optional[str] = Query(None, pattern="^(camera|thermal|lidar|acoustic|radar|rf)$"),
    object_class: Optional[str] = None,
    mission_id: Optional[str] = None,
    threat_level: Optional[str] = Query(None, pattern="^(unknown|benign|suspicious|hostile)$"),
    since_minutes: Optional[int] = Query(None, ge=1, le=10080),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List events with filters and pagination."""
    result = perception_service.list_events(
        db=db,
        status=status,
        sensor_id=sensor_id,
        sensor_type=sensor_type,
        object_class=object_class,
        mission_id=mission_id,
        threat_level=threat_level,
        since_minutes=since_minutes,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [perception_service.to_dict(e) for e in result["items"]],
        "pagination": result["pagination"],
    }


@router.get("/perception/events/active")
async def list_active(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all events still considered active (new / tracking / escalated)."""
    events = perception_service.active_events(db)
    return {
        "items": [perception_service.to_dict(e) for e in events],
        "count": len(events),
    }


@router.get("/perception/events/{event_id}")
async def get_event(
    event_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    event = perception_service.get(db, event_id)
    if not event:
        raise HTTPException(404, "Event not found")
    return perception_service.to_dict(event)


@router.patch("/perception/events/{event_id}/status")
async def update_status(
    event_id: str,
    body: StatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        event = perception_service.update_status(db, event_id, body.status)
    except PerceptionServiceError as e:
        raise HTTPException(400, str(e))
    return perception_service.to_dict(event)


@router.patch("/perception/events/{event_id}/threat")
async def update_threat(
    event_id: str,
    body: ThreatUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        event = perception_service.set_threat(
            db, event_id, body.threat_level, body.threat_score
        )
    except PerceptionServiceError as e:
        raise HTTPException(400, str(e))
    return perception_service.to_dict(event)

@router.post("/perception/events/{event_id}/link-mission")
async def link_event_to_mission(
    event_id: str,
    body: LinkMissionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Correlate a perception event with a mission. Used when a response
    mission is created in reaction to a detection."""
    try:
        event = perception_service.link_to_mission(db, event_id, body.mission_id)
    except PerceptionServiceError as e:
        raise HTTPException(400, str(e))
    return perception_service.to_dict(event)

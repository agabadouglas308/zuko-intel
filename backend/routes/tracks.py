"""
Tracks API — live object tracking, ranked by threat.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Any, Dict, Optional

from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.track_service import track_service
from backend.services.perception_service import perception_service
from src.tracks import TrackStatus


router = APIRouter()


class StatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(new|tracking|lost|engaged|resolved|dismissed)$")


@router.get("/tracks")
async def list_tracks(
    status: Optional[str] = Query(None, pattern="^(new|tracking|lost|engaged|resolved|dismissed)$"),
    object_class: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    ranked: bool = Query(True),
    since_minutes: Optional[int] = Query(None, ge=1, le=10080),
    current_user: User = Depends(get_current_user),
):
    tracks = track_service.list_tracks(
        status=status, object_class=object_class, limit=limit,
        ranked=ranked, since_minutes=since_minutes,
    )
    return {
        "count": len(tracks),
        "items": [t.to_dict() for t in tracks],
    }


@router.get("/tracks/{track_id}")
async def get_track(track_id: str, current_user: User = Depends(get_current_user)):
    t = track_service.get(track_id)
    if not t:
        raise HTTPException(404, "Track not found")
    return t.to_dict()


class IntelIngestRequest(BaseModel):
    """
    External intel feed entry. The shape mirrors PerceptionEvent so it
    flows through the same association logic. Intel sources have no
    sensor hardware; they're tagged with source='intel'.
    """
    source_id: str = Field(..., min_length=1, max_length=64)
    source_type: str = Field(..., pattern="^(satellite|radar|sigint|osint|humint|link)$")
    object_class: str = Field(..., min_length=1, max_length=64)
    confidence: float = Field(..., ge=0.0, le=1.0)

    lat: Optional[float] = Field(None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(None, ge=-180.0, le=180.0)
    alt_msl: Optional[float] = None

    heading_deg: Optional[float] = Field(None, ge=0.0, lt=360.0)
    speed_mps: Optional[float] = Field(None, ge=0.0)

    threat_level: Optional[str] = Field(None, pattern="^(unknown|benign|suspicious|hostile)$")
    threat_score: Optional[float] = Field(None, ge=0.0, le=1.0)

    details: Optional[Dict[str, Any]] = None
    context: Optional[Dict[str, Any]] = None


@router.post("/tracks/intel")
async def ingest_intel(
    body: IntelIngestRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Accept an external intel feed entry (satellite / radar / SIGINT /
    OSINT / HUMINT) and route it through the same ingest path as a
    sensor detection. Creates or updates a Track.

    The resulting PerceptionEvent has sensor_type='camera' (the closest
    existing enum) but details.intel_source_type records the real feed.
    """
    from backend.database import SessionLocal
    db = SessionLocal()
    try:
        event = perception_service.ingest(
            db=db,
            sensor_id=body.source_id,
        sensor_type="camera",   # closest existing enum; real type in details
        object_class=body.object_class,
        confidence=body.confidence,
        lat=body.lat, lng=body.lng, alt_msl=body.alt_msl,
        heading_deg=body.heading_deg, speed_mps=body.speed_mps,
        details={
            **(body.details or {}),
            "intel_source_type": body.source_type,
            "intel": True,
        },
        context=body.context,
            created_by=current_user.username,
        )
    finally:
        db.close()

    return {
        "ok": True,
        "event_id": event.id,
        "threat_level": event.threat_level,
        "threat_score": event.threat_score,
    }


@router.get("/tracks/{track_id}/chain")
async def get_track_chain(
    track_id: str,
    current_user: User = Depends(get_current_user),
):
    """
    Return the decision chain linked to this track, if any.
    """
    chain = track_service.get_chain_for_track(track_id)
    if chain is None:
        raise HTTPException(404, "No decision chain linked to this track")
    return chain


@router.patch("/tracks/{track_id}/status")
async def update_status(
    track_id: str,
    body: StatusUpdate,
    current_user: User = Depends(get_current_user),
):
    try:
        t = track_service.transition(track_id, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not t:
        raise HTTPException(404, "Track not found")
    return t.to_dict()

"""
Tracks API — live object tracking, ranked by threat.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Optional

from backend.models import User
from backend.routes.auth import get_current_user
from backend.services.track_service import track_service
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
    current_user: User = Depends(get_current_user),
):
    tracks = track_service.list_tracks(
        status=status, object_class=object_class, limit=limit, ranked=ranked,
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

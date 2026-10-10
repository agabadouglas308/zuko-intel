"""
Fleet API — exposes the in-memory fleet registry + swarm policy state.

Endpoints:
  GET    /fleet/list               list all registered fleets
  GET    /fleet/{fleet_id}         get one fleet
  POST   /fleet                    register a fleet from a dict
  DELETE /fleet/{fleet_id}         unregister a fleet
  GET    /fleet/{fleet_id}/members list members with current telemetry
  POST   /fleet/{fleet_id}/evaluate  run swarm policy evaluation now
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import Any, Dict, List, Optional

from backend.models import User
from backend.routes.auth import get_current_user
from src.fleet import (
    fleet_registry,
    Fleet,
    SwarmPolicyEngine,
    fleet_event_buffer,
)
from backend.services.mce_service import mce_service
from backend.services.fleet_service import fleet_service

router = APIRouter()


class SimulateRequest(BaseModel):
    kind: str = Field(..., pattern="^(promote_leader|relay_position|hold_position|vehicle_handoff)$")
    vehicle_id: Optional[str] = None
    reason: Optional[str] = "DEMO — synthetic event"
    details: Optional[Dict[str, Any]] = None


class FleetCreateRequest(BaseModel):
    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=120)
    members: List[Dict[str, Any]] = Field(default_factory=list)
    parent_fleet_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


@router.get("/fleet/list")
async def list_fleets(current_user: User = Depends(get_current_user)):
    return {
        "fleets": [f.to_dict() for f in fleet_registry.all()],
        "stats": fleet_registry.stats(),
    }


@router.get("/fleet/{fleet_id}")
async def get_fleet(fleet_id: str, current_user: User = Depends(get_current_user)):
    f = fleet_registry.get(fleet_id)
    if not f:
        raise HTTPException(404, "Fleet not found")
    return f.to_dict()


@router.post("/fleet")
async def register_fleet(
    body: FleetCreateRequest,
    current_user: User = Depends(get_current_user),
):
    data = body.model_dump()
    f = Fleet.from_dict({**data, "id": body.id}) if body.id else Fleet.from_dict(data)
    fleet_service.save_fleet(f)
    return f.to_dict()


@router.delete("/fleet/{fleet_id}")
async def delete_fleet(fleet_id: str, current_user: User = Depends(get_current_user)):
    if not fleet_service.delete_fleet(fleet_id):
        raise HTTPException(404, "Fleet not found")
    return {"ok": True}


@router.get("/fleet/{fleet_id}/members")
async def get_fleet_members(fleet_id: str, current_user: User = Depends(get_current_user)):
    f = fleet_registry.get(fleet_id)
    if not f:
        raise HTTPException(404, "Fleet not found")

    from backend.services.simulation_service import simulation_manager
    out = []
    for m in f.members:
        v = simulation_manager.get_vehicle(m.vehicle_id)
        t = v.telemetry() if v else None
        out.append({
            "vehicle_id": m.vehicle_id,
            "role": m.role,
            "metadata": m.metadata,
            "telemetry": t,
        })
    return {"fleet_id": f.id, "name": f.name, "members": out}


@router.get("/fleet/{fleet_id}/events")
async def get_fleet_events(
    fleet_id: str,
    limit: int = 50,
    since: Optional[float] = None,
    current_user: User = Depends(get_current_user),
):
    """Return recent swarm policy events for this fleet."""
    f = fleet_registry.get(fleet_id)
    if not f:
        raise HTTPException(404, "Fleet not found")
    events = fleet_event_buffer.list(fleet_id, limit=limit, since_ts=since)
    return {
        "fleet_id": fleet_id,
        "count": len(events),
        "items": [e.to_dict() for e in events],
    }


@router.post("/fleet/{fleet_id}/simulate")
async def simulate_fleet_event(
    fleet_id: str,
    body: SimulateRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Demo-only: inject a synthetic swarm policy event into the fleet
    event feed. NOT a real action. Used to demonstrate the feed
    without waiting for a real leader-loss or effector-fire condition.
    """
    f = fleet_registry.get(fleet_id)
    if not f:
        raise HTTPException(404, "Fleet not found")

    # Resolve vehicle_id if not provided
    vid = body.vehicle_id
    if not vid:
        # promote_leader -> pick first follower; others -> pick leader
        if body.kind == "promote_leader":
            followers = f.get_followers()
            vid = followers[0].vehicle_id if followers else (f.members[0].vehicle_id if f.members else "unknown")
        else:
            leader = f.get_leader()
            vid = leader.vehicle_id if leader else (f.members[0].vehicle_id if f.members else "unknown")

    ev = fleet_service.append_event(
        fleet_id=fleet_id,
        kind=body.kind,
        vehicle_id=vid,
        reason=body.reason or "DEMO — synthetic event",
        details=body.details or {"demo": True},
        actor="demo",
    )
    return {"ok": True, "event": ev.to_dict()}


@router.post("/fleet/{fleet_id}/evaluate")
async def evaluate_policy(
    fleet_id: str,
    now: Optional[float] = None,
    current_user: User = Depends(get_current_user),
):
    """Run swarm policy right now and return the actions."""
    import time as _time
    from backend.services.simulation_service import simulation_manager
    from src.fleet import SwarmPolicyEngine

    f = fleet_registry.get(fleet_id)
    if not f:
        raise HTTPException(404, "Fleet not found")

    telemetry: Dict[str, Dict[str, Any]] = {}
    comms: Dict[str, float] = {}
    t_now = now if now is not None else _time.time()
    for m in f.members:
        v = simulation_manager.get_vehicle(m.vehicle_id)
        if v:
            telemetry[m.vehicle_id] = v.telemetry()
            comms[m.vehicle_id] = t_now

    engine = SwarmPolicyEngine()
    actions = engine.evaluate(
        fleet=f,
        telemetry=telemetry,
        comms_last_seen=comms,
        now=t_now,
        active_effector_events=[],
        ground_origin={"x": 0.0, "y": 0.0},
    )
    return {"actions": [a.to_dict() for a in actions]}

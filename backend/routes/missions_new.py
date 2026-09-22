from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any
import uuid

from backend.database import get_db
from backend.models import (
    MissionV2 as Mission, MissionTaskV2 as MissionTask,
    MissionEventV2 as MissionEvent, MissionState, MissionType,
    User,
)
from backend.routes.auth import get_current_user
from backend.services.mce_service import mce_service
from backend.services.simulation_service import simulation_manager
from backend.services.weather_service import weather_service
from backend.services.airspace_service import airspace_service
from backend.services.solar_service import solar_service
from backend.services.geo_service import geo_service
from src.mce.htn.mission_planner import MissionHTNPlanner
from src.mce.pcs.mission_pcs import MissionPCS
from src.mce.llm.advisor import MissionAdvisor
from src.governance.audit_logger import AuditLogger

router = APIRouter()
planner = MissionHTNPlanner()
pcs = MissionPCS()
advisor = MissionAdvisor()


from pydantic import Field, field_validator


class MissionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    objective: str = Field(..., min_length=3, max_length=1000)
    mission_type: Optional[str] = Field(None, pattern="^(inspect|patrol|search|deliver|custom)$")
    parameters: Optional[Dict[str, Any]] = None
    vehicle_id: Optional[str] = Field(None, max_length=64)     # legacy single-vehicle
    vehicle_ids: Optional[List[str]] = Field(None)              # multi-vehicle
    constraints: Optional[Dict[str, Any]] = None
    use_llm: bool = True

    @field_validator("name", "objective")
    @classmethod
    def strip_and_reject_empty(cls, v: str):
        s = v.strip()
        if not s:
            raise ValueError("must not be empty or whitespace")
        return s

    @field_validator("parameters", "constraints")
    @classmethod
    def check_size(cls, v):
        if v is None:
            return v
        # Reject absurdly large payloads
        import json as _json
        if len(_json.dumps(v)) > 20000:
            raise ValueError("payload too large (max 20KB)")
        return v


class MissionPlanResponse(BaseModel):
    mission_id: str
    state: str
    mission_type: str
    plan: List[Dict[str, Any]]
    pcs_result: Dict[str, Any]


class MissionResponse(BaseModel):
    id: str
    name: str
    state: str
    mission_type: str
    objective: str
    assigned_vehicles: List[str]
    created_at: str


@router.post("/missions", response_model=MissionResponse)
async def create_mission(
    req: MissionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 1. Determine mission_type and parameters
    mission_type = req.mission_type
    parameters = req.parameters or {}

    if not mission_type and req.use_llm:
        interpretation = advisor.interpret_objective(req.objective)
        mission_type = interpretation.get("mission_type", "custom")
        parameters = interpretation.get("parameters", {})
        AuditLogger.log("MISSION_INTERPRETED", {
            "objective": req.objective,
            "mission_type": mission_type,
            "parameters": parameters,
            "reasoning": interpretation.get("reasoning", ""),
        })
    elif not mission_type:
        mission_type = "custom"

    # 2. Plan
    plan = planner.plan(mission_type, req.objective, parameters)

    # 3. Assign vehicle(s)
    vehicle_ids = req.vehicle_ids or ([req.vehicle_id] if req.vehicle_id else None)
    if not vehicle_ids:
        available = simulation_manager.list_vehicles()
        if not available:
            raise HTTPException(400, "No simulation vehicles available")
        vehicle_ids = [available[0]]

    # Validate all vehicles exist
    primary_telemetry = None
    for vid in vehicle_ids:
        v = simulation_manager.get_vehicle(vid)
        if not v:
            raise HTTPException(404, f"Vehicle {vid} not found")
        if primary_telemetry is None:
            primary_telemetry = v.telemetry()

    telemetry = primary_telemetry

    # 4. PCS validation
    constraints = req.constraints or {
        "max_altitude": 120.0,
        "geofence": {"min_x": -500, "max_x": 500, "min_y": -500, "max_y": 500},
        "min_battery_reserve_pct": 20.0,
        "battery_capacity_wh": 100.0,
    }

    # Attach current weather so the PCS can enforce wind/visibility limits
    try:
        constraints["weather"] = await weather_service.get()
    except Exception:
        pass

    # Attach solar state (for daylight constraints on inspect missions)
    try:
        constraints["solar"] = solar_service.get()
    except Exception:
        pass

    # Attach the mission type so the PCS can decide if daylight is required
    constraints["mission_type"] = mission_type

    # Attach airspace (airports + restricted zones; skip live aircraft for latency)
    try:
        airports = await airspace_service.get_airports()
        zones = airspace_service.get_zones()
        lat0, lng0, _ = geo_service.get()
        constraints["airspace"] = {
            "origin": {"lat": lat0, "lng": lng0},
            "airports": airports,
            "restricted_zones": zones,
            "min_airport_distance_km": 2.0,
        }
    except Exception:
        pass

    pcs_result = pcs.validate_plan(plan, constraints, telemetry)

    # 5. Persist mission
    mission = Mission(
        id=str(uuid.uuid4()),
        name=req.name,
        mission_type=MissionType(mission_type) if mission_type in [m.value for m in MissionType] else MissionType.CUSTOM,
        objective=req.objective,
        state=MissionState.AWAITING_APPROVAL,
        plan=plan,
        constraints=constraints,
        assigned_vehicles=vehicle_ids,
        created_by=current_user.username,
    )
    db.add(mission)
    db.commit()
    db.refresh(mission)

    # Store the PCS result as an event
    evt = MissionEvent(
        mission_id=mission.id,
        event_type="plan_validated",
        actor="system",
        details=pcs_result,
    )
    db.add(evt)
    db.commit()

    AuditLogger.log("MISSION_CREATED", {
        "mission_id": mission.id,
        "mission_type": mission_type,
        "vehicle_ids": vehicle_ids,
        "pcs_valid": pcs_result["valid"],
    })

    if not pcs_result["valid"]:
        # Log but still return; user can choose to abort or investigate
        AuditLogger.log("MISSION_PCS_REJECTED", {
            "mission_id": mission.id,
            "violations": pcs_result["violations"],
        })

    return MissionResponse(
        id=mission.id,
        name=mission.name,
        state=mission.state.value,
        mission_type=mission.mission_type.value,
        objective=mission.objective,
        assigned_vehicles=mission.assigned_vehicles,
        created_at=mission.created_at.isoformat() if mission.created_at else "",
    )


@router.get("/missions/{mission_id}/plan")
async def get_mission_plan(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = db.query(Mission).filter(Mission.id == mission_id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    return {"mission_id": mission.id, "plan": mission.plan, "state": mission.state.value}


@router.post("/missions/{mission_id}/approve")
async def approve_mission(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in ["admin", "approver"]:
        raise HTTPException(403, "Only admin/approver can approve missions")

    mission = db.query(Mission).filter(Mission.id == mission_id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    if mission.state != MissionState.AWAITING_APPROVAL:
        raise HTTPException(400, f"Mission is not awaiting approval (state={mission.state.value})")

    mission.state = MissionState.APPROVED
    mission.approved_by = current_user.username
    db.commit()

    AuditLogger.log("MISSION_APPROVED", {"mission_id": mission.id, "approved_by": current_user.username})
    return {"ok": True, "state": mission.state.value}


@router.post("/missions/{mission_id}/execute")
async def execute_mission(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Start executing an approved mission.
    The caller must supply their JWT token; it will be forwarded to the MCE
    so it can call the sim API on their behalf.
    """
    mission = db.query(Mission).filter(Mission.id == mission_id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    if mission.state != MissionState.APPROVED:
        raise HTTPException(400, f"Mission must be APPROVED first (state={mission.state.value})")

    # Extract token from Authorization header — FastAPI does not give it to us directly
    from fastapi import Request
    # Simplification: we assume a middleware or you pass the token in body.
    # For now, we use a short-lived service token generated by auth.py.
    # Placeholder: use the mission creator's user id to look up nothing; instead we
    # ask the caller to hit this endpoint with the token, and we grab it from headers.
    raise HTTPException(500, "Execute endpoint requires token forwarding — see /missions/{id}/execute-with-token")


@router.post("/missions/{mission_id}/execute-with-token")
async def execute_mission_with_token(
    mission_id: str,
    body: Dict[str, str],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Execute a mission. Body must contain {"token": "<jwt>"} so the MCE can
    call the sim API on the caller's behalf.
    """
    token = body.get("token")
    if not token:
        raise HTTPException(400, "Body must contain 'token'")

    mission = db.query(Mission).filter(Mission.id == mission_id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    if mission.state != MissionState.APPROVED:
        raise HTTPException(400, f"Mission must be APPROVED first (state={mission.state.value})")

    started = mce_service.start_mission(mission_id, token)
    if not started:
        raise HTTPException(400, "Mission already running")

    return {"ok": True, "message": "Mission execution started"}


@router.post("/missions/{mission_id}/pause")
async def pause_mission(
    mission_id: str, current_user: User = Depends(get_current_user)
):
    mce_service.pause_mission(mission_id)
    return {"ok": True}


@router.post("/missions/{mission_id}/resume")
async def resume_mission(
    mission_id: str, current_user: User = Depends(get_current_user)
):
    mce_service.resume_mission(mission_id)
    return {"ok": True}


@router.post("/missions/{mission_id}/abort")
async def abort_mission(
    mission_id: str, current_user: User = Depends(get_current_user)
):
    mce_service.abort_mission(mission_id)
    return {"ok": True}


@router.get("/missions")
async def list_missions(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    missions = db.query(Mission).order_by(Mission.created_at.desc()).limit(50).all()
    return [
        {
            "id": m.id,
            "name": m.name,
            "state": m.state.value,
            "mission_type": m.mission_type.value,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in missions
    ]


@router.get("/missions/{mission_id}")
async def get_mission(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = db.query(Mission).filter(Mission.id == mission_id).first()
    if not mission:
        raise HTTPException(404, "Mission not found")
    return {
        "id": mission.id,
        "name": mission.name,
        "state": mission.state.value,
        "mission_type": mission.mission_type.value,
        "objective": mission.objective,
        "plan": mission.plan,
        "constraints": mission.constraints,
        "assigned_vehicles": mission.assigned_vehicles,
        "created_by": mission.created_by,
        "approved_by": mission.approved_by,
        "created_at": mission.created_at.isoformat() if mission.created_at else None,
        "started_at": mission.started_at.isoformat() if mission.started_at else None,
        "completed_at": mission.completed_at.isoformat() if mission.completed_at else None,
        "error_message": mission.error_message,
    }


@router.get("/missions/{mission_id}/events")
async def get_mission_events(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    events = (
        db.query(MissionEvent)
        .filter(MissionEvent.mission_id == mission_id)
        .order_by(MissionEvent.timestamp.asc())
        .all()
    )
    return [
        {
            "timestamp": e.timestamp.isoformat() if e.timestamp else None,
            "event_type": e.event_type,
            "actor": e.actor,
            "details": e.details,
        }
        for e in events
    ]


# ---------------------------------------------------------------------------
# WebSocket: live mission event stream
# ---------------------------------------------------------------------------
import asyncio as _asyncio
from fastapi import WebSocket, WebSocketDisconnect, Query
from jose import JWTError, jwt
from backend.database import SessionLocal
from backend.config import settings


@router.websocket("/missions/{mission_id}/ws")
async def mission_events_ws(websocket: WebSocket, mission_id: str, token: str = Query(...)):
    """Stream mission events live. Connect with ?token=<jwt>."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username = payload.get("sub")
        if not username:
            await websocket.close(code=1008)
            return
    except JWTError:
        await websocket.close(code=1008)
        return

    await websocket.accept()
    db = SessionLocal()
    try:
        last_id = 0

        existing = (
            db.query(MissionEvent)
            .filter(MissionEvent.mission_id == mission_id)
            .order_by(MissionEvent.timestamp.asc())
            .all()
        )
        for e in existing:
            await websocket.send_json({
                "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                "event_type": e.event_type,
                "actor": e.actor,
                "details": e.details,
            })
            last_id = e.id

        while True:
            await _asyncio.sleep(1.0)

            new_events = (
                db.query(MissionEvent)
                .filter(MissionEvent.mission_id == mission_id, MissionEvent.id > last_id)
                .order_by(MissionEvent.timestamp.asc())
                .all()
            )
            for e in new_events:
                await websocket.send_json({
                    "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                    "event_type": e.event_type,
                    "actor": e.actor,
                    "details": e.details,
                })
                last_id = e.id

            mission = db.query(Mission).filter(Mission.id == mission_id).first()
            if mission and mission.state.value in ("completed", "failed", "aborted"):
                await _asyncio.sleep(0.5)
                final = (
                    db.query(MissionEvent)
                    .filter(MissionEvent.mission_id == mission_id, MissionEvent.id > last_id)
                    .order_by(MissionEvent.timestamp.asc())
                    .all()
                )
                for e in final:
                    await websocket.send_json({
                        "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                        "event_type": e.event_type,
                        "actor": e.actor,
                        "details": e.details,
                    })
                break

    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass
    finally:
        db.close()

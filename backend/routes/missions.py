import sys
import os
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from src.mce.core.mission import Mission as CoreMission, Waypoint as CoreWaypoint
from src.mce.htn.planner import HTNPlanner
from src.mce.pcs.solver import PredictiveConstraintSolver
from src.governance.audit_logger import AuditLogger

from backend.database import get_db
from backend.models import Mission as MissionModel, MissionStatus, AuditLog
from backend.schemas import MissionCreate, MissionResponse, ValidationResponse

router = APIRouter()

@router.post("/mission/validate", response_model=ValidationResponse)
async def validate_mission(mission_data: MissionCreate, db: Session = Depends(get_db)):
    core_mission = CoreMission(
        name=mission_data.name,
        waypoints=[CoreWaypoint(x=wp.x, y=wp.y, z=wp.z, tolerance=wp.tolerance) for wp in mission_data.waypoints],
        battery_capacity=mission_data.battery_capacity,
        max_altitude=mission_data.max_altitude
    )

    planner = HTNPlanner()
    tasks = planner.decompose(core_mission)

    solver = PredictiveConstraintSolver()
    is_valid = solver.validate(core_mission)

    battery_margin = None
    if is_valid:
        total = 0.0
        prev = None
        for wp in core_mission.waypoints:
            if prev:
                total += ((wp.x - prev.x)**2 + (wp.y - prev.y)**2 + (wp.z - prev.z)**2) ** 0.5
            prev = wp
        total += 20.0
        energy = total * 0.5
        battery_margin = core_mission.battery_capacity - energy

    db_mission = MissionModel(
        id=core_mission.mission_id,
        name=core_mission.name,
        waypoints=[{"x": wp.x, "y": wp.y, "z": wp.z, "tolerance": wp.tolerance} for wp in core_mission.waypoints],
        battery_capacity=core_mission.battery_capacity,
        max_altitude=core_mission.max_altitude,
        status=MissionStatus.PLANNING if is_valid else MissionStatus.FAILED
    )
    db.add(db_mission)
    db.commit()
    db.refresh(db_mission)

    AuditLogger.log("MISSION_VALIDATED", {
        "mission_id": core_mission.mission_id,
        "valid": is_valid,
        "violations": solver.get_violations() if not is_valid else []
    })

    audit_entry = AuditLog(
        action="MISSION_VALIDATED",
        mission_id=core_mission.mission_id,
        details={"valid": is_valid, "violations": solver.get_violations() if not is_valid else []}
    )
    db.add(audit_entry)
    db.commit()

    return ValidationResponse(
        mission_id=core_mission.mission_id,
        is_valid=is_valid,
        violations=solver.get_violations(),
        battery_margin=battery_margin,
        status="approved" if is_valid else "rejected"
    )

@router.get("/mission/{mission_id}", response_model=MissionResponse)
async def get_mission(mission_id: str, db: Session = Depends(get_db)):
    mission = db.query(MissionModel).filter(MissionModel.id == mission_id).first()
    if not mission:
        raise HTTPException(status_code=404, detail="Mission not found")

    return MissionResponse(
        id=mission.id,
        name=mission.name,
        waypoints=mission.waypoints,
        battery_capacity=mission.battery_capacity,
        max_altitude=mission.max_altitude,
        status=mission.status.value,
        created_at=mission.created_at,
        updated_at=mission.updated_at,
        completed_at=mission.completed_at,
        error_message=mission.error_message
    )

@router.get("/missions", response_model=list[MissionResponse])
async def list_missions(db: Session = Depends(get_db)):
    missions = db.query(MissionModel).order_by(MissionModel.created_at.desc()).limit(100).all()
    return [
        MissionResponse(
            id=m.id,
            name=m.name,
            waypoints=m.waypoints,
            battery_capacity=m.battery_capacity,
            max_altitude=m.max_altitude,
            status=m.status.value,
            created_at=m.created_at,
            updated_at=m.updated_at,
            completed_at=m.completed_at,
            error_message=m.error_message
        ) for m in missions
    ]

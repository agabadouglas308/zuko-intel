"""Governed effector release.

The mission authorizes the sortie; this authorizes the effect. Every
release needs its own commander approval, passes PCS-style checks
(declared effector, range, tier, prohibitions), and terminates in the
dry-run adapter unless a reviewed hardware adapter is enabled.
"""
import math
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import (
    ApprovalRequest, ApprovalStatus, EffectorRelease,
    MissionV2 as Mission, MissionState, User,
)
from backend.routes.auth import get_current_user
from backend.approval_agent import ApprovalService
from backend.services.simulation_service import simulation_manager
from backend.services.decision_audit_service import (
    decision_audit_service, NODE_EFFECTOR,
)
from src.capability.profile import CapabilityProfile
from src.effectors import get_adapter
from src.governance.audit_logger import AuditLogger
from src.util.time import utcnow

router = APIRouter()


class TargetModel(BaseModel):
    x: float
    y: float
    z: float = 0.0


class ReleaseRequest(BaseModel):
    effector_id: str = Field(..., min_length=1, max_length=64)
    target: TargetModel
    duration_s: float = Field(0.0, ge=0.0, le=300.0)


def _mission_for_user(db: Session, mission_id: str, user: User) -> Mission:
    from backend.routes.missions_new import _mission_for_user as lookup
    return lookup(db, mission_id, user)


def _require_control(mission: Mission, user: User) -> None:
    if user.role not in ("admin", "approver") and mission.created_by != user.username:
        raise HTTPException(403, "Insufficient permissions for this mission")


def _release_for_user(db: Session, release_id: str, user: User) -> EffectorRelease:
    release = db.query(EffectorRelease).filter(EffectorRelease.id == release_id).first()
    if not release:
        raise HTTPException(404, "Release not found")
    _mission_for_user(db, release.mission_id, user)  # tenant/ownership check
    return release


@router.post("/missions/{mission_id}/effectors/releases")
async def request_release(
    mission_id: str,
    body: ReleaseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Request a release. Creates a commander approval; fires nothing."""
    mission = _mission_for_user(db, mission_id, current_user)
    _require_control(mission, current_user)

    if mission.state not in (MissionState.APPROVED, MissionState.EXECUTING):
        raise HTTPException(
            400, f"Mission must be approved or executing (state={mission.state.value})"
        )

    vehicle_ids = mission.assigned_vehicles or []
    if not vehicle_ids:
        raise HTTPException(400, "Mission has no assigned vehicle")
    vehicle = simulation_manager.get_vehicle(vehicle_ids[0])
    if vehicle is None:
        raise HTTPException(404, "Assigned vehicle is not available")

    profile = CapabilityProfile.from_dict(getattr(vehicle, "capabilities", None) or {})
    effector = profile.get_effector(body.effector_id)
    if effector is None:
        available = [e.id for e in profile.effectors]
        raise HTTPException(
            422,
            f"Vehicle does not carry effector '{body.effector_id}'. Available: {available or ['none']}",
        )

    constraints = mission.constraints or {}
    tier = int(constraints.get("authorization_tier", 0))
    if effector.min_authorization_tier > tier:
        raise HTTPException(
            403,
            f"'{body.effector_id}' requires authorization tier "
            f">= {effector.min_authorization_tier}; mission tier is {tier}",
        )

    # Range check against the vehicle's current position.
    pos = getattr(vehicle, "position", [0.0, 0.0, 0.0])
    distance = math.dist(
        [pos[0], pos[1], pos[2]],
        [body.target.x, body.target.y, body.target.z],
    )
    if effector.range_m and distance > effector.range_m:
        raise HTTPException(
            422,
            f"Target {distance:.1f} m away exceeds '{body.effector_id}' range "
            f"{effector.range_m:.0f} m",
        )

    # Immutable prohibitions declared on the effector profile.
    target_class = str(constraints.get("target_class", "unknown")).lower()
    if "personnel" in effector.prohibitions and target_class == "person":
        raise HTTPException(403, "Effector prohibits release against personnel")
    if (
        "civilian_airspace" in effector.prohibitions
        and constraints.get("target_in_civilian_airspace")
    ):
        raise HTTPException(403, "Effector prohibits release in civilian airspace")

    release = EffectorRelease(
        id=str(uuid.uuid4()),
        mission_id=mission.id,
        effector_id=body.effector_id,
        target=body.target.model_dump(),
        duration_s=body.duration_s,
        state="pending_approval",
        requested_by=current_user.username,
        simulated=1,
        detail={"distance_m": round(distance, 2), "tier": tier},
    )
    db.add(release)
    db.commit()
    db.refresh(release)

    approval_request_id = ApprovalService(db, current_user).create_request(
        action_type="effector_release",
        action_details={
            "release_id": release.id,
            "mission_id": mission.id,
            "effector_id": body.effector_id,
            "target": body.target.model_dump(),
            "tier": tier,
            "distance_m": round(distance, 2),
        },
        required_signatures=1,
        required_roles=["commander"],
    )
    release.approval_request_id = approval_request_id
    db.commit()
    db.refresh(release)

    from backend.routes.missions_new import _emit_mission_event
    _emit_mission_event(
        db,
        mission_id=mission.id,
        event_type="effector_release_requested",
        actor=current_user.username,
        details={
            "release_id": release.id,
            "effector_id": body.effector_id,
            "target": release.target,
            "approval_request_id": approval_request_id,
        },
    )
    AuditLogger.log("EFFECTOR_RELEASE_REQUESTED", {
        "release_id": release.id,
        "mission_id": mission.id,
        "effector_id": body.effector_id,
        "by": current_user.username,
        "distance_m": round(distance, 2),
    })

    return {
        "release_id": release.id,
        "state": release.state,
        "effector_id": release.effector_id,
        "approval_request_id": approval_request_id,
        "distance_m": round(distance, 2),
        "simulated": True,
        "required_roles": ["commander"],
    }


@router.post("/effector/releases/{release_id}/authorize")
async def authorize_release(
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Confirm the commander approved this specific release."""
    release = _release_for_user(db, release_id, current_user)
    if release.state != "pending_approval":
        raise HTTPException(400, f"Release is {release.state}, not pending_approval")

    approval = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.request_id == release.approval_request_id)
        .first()
    )
    if approval is None or approval.status != ApprovalStatus.APPROVED:
        raise HTTPException(
            409,
            detail={
                "message": "Release is not approved",
                "status": approval.status.value if approval else "missing",
            },
        )

    release.state = "approved"
    release.authorized_by = current_user.username
    db.commit()
    db.refresh(release)
    return {"release_id": release.id, "state": release.state, "authorized_by": release.authorized_by}


@router.post("/effector/releases/{release_id}/fire")
async def fire_release(
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Execute an authorized release through the configured adapter."""
    release = _release_for_user(db, release_id, current_user)
    _require_control(_mission_for_user(db, release.mission_id, current_user), current_user)

    if release.state != "approved":
        raise HTTPException(400, f"Release must be approved first (state={release.state})")

    adapter = get_adapter(release.effector_id)
    result = adapter.release({
        "release_id": release.id,
        "effector_id": release.effector_id,
        "target": release.target,
        "duration_s": release.duration_s,
    })

    release.state = "completed"
    release.simulated = 1 if adapter.simulated else 0
    release.started_at = utcnow()
    release.ended_at = utcnow()
    release.detail = {**(release.detail or {}), "adapter": adapter.name, "result": result}
    db.commit()
    db.refresh(release)

    from backend.routes.missions_new import _emit_mission_event
    _emit_mission_event(
        db,
        mission_id=release.mission_id,
        event_type="effector_fired",
        actor=current_user.username,
        details={
            "release_id": release.id,
            "effector_id": release.effector_id,
            "target": release.target,
            "simulated": bool(release.simulated),
            "adapter": adapter.name,
        },
    )

    try:
        chains = decision_audit_service.list_chains(
            db=db, mission_id=release.mission_id, limit=5,
        )
        for chain in chains["items"]:
            if not decision_audit_service.is_closed(db, chain["decision_id"]):
                decision_audit_service.append_node(
                    db=db,
                    decision_id=chain["decision_id"],
                    node_type=NODE_EFFECTOR,
                    summary=(
                        f"Effector '{release.effector_id}' released "
                        f"({'dry-run' if release.simulated else 'hardware'})"
                    ),
                    payload={
                        "release_id": release.id,
                        "effector_id": release.effector_id,
                        "target": release.target,
                        "duration_s": release.duration_s,
                        "simulated": bool(release.simulated),
                        "adapter": adapter.name,
                        "approved_by": release.authorized_by,
                    },
                    actor=current_user.username,
                )
    except Exception:
        pass

    AuditLogger.log("EFFECTOR_FIRED", {
        "release_id": release.id,
        "mission_id": release.mission_id,
        "effector_id": release.effector_id,
        "simulated": bool(release.simulated),
        "by": current_user.username,
    })

    return {
        "release_id": release.id,
        "state": release.state,
        "simulated": bool(release.simulated),
        "adapter": adapter.name,
        "result": result,
    }


@router.post("/effector/releases/{release_id}/abort")
async def abort_release(
    release_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    release = _release_for_user(db, release_id, current_user)
    if release.state in ("completed", "aborted", "denied"):
        raise HTTPException(400, f"Release is already terminal ({release.state})")
    adapter = get_adapter(release.effector_id)
    try:
        adapter.abort(release.id)
    except Exception:
        pass
    release.state = "aborted"
    release.ended_at = utcnow()
    db.commit()
    return {"release_id": release.id, "state": release.state}


@router.get("/missions/{mission_id}/effectors/releases")
async def list_releases(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _mission_for_user(db, mission_id, current_user)
    releases = (
        db.query(EffectorRelease)
        .filter(EffectorRelease.mission_id == mission_id)
        .order_by(EffectorRelease.created_at.asc())
        .all()
    )
    return {
        "mission_id": mission_id,
        "releases": [
            {
                "release_id": r.id,
                "effector_id": r.effector_id,
                "state": r.state,
                "target": r.target,
                "duration_s": r.duration_s,
                "requested_by": r.requested_by,
                "authorized_by": r.authorized_by,
                "simulated": bool(r.simulated),
                "approval_request_id": r.approval_request_id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in releases
        ],
    }

import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any
import uuid

from backend.database import get_db
from backend.config import settings
from backend.models import (
    MissionV2 as Mission, MissionTaskV2 as MissionTask,
    MissionEventV2 as MissionEvent, MissionState, MissionType,
    ApprovalRequest, ApprovalStatus,
    User,
)
from backend.routes.auth import get_current_user
from backend.dependencies import get_tenant
from src.tenancy.context import TenantContext
from backend.services.mce_service import mce_service
from backend.services.simulation_service import simulation_manager
from backend.services.weather_service import weather_service
from backend.services.airspace_service import airspace_service
from backend.services.solar_service import solar_service
from backend.services.mission_policy_service import mission_policy_service
from backend.services.decision_audit_service import (
    decision_audit_service,
    NODE_APPROVAL,
)
from backend.services.geo_service import geo_service
from src.mce.htn.mission_planner import MissionHTNPlanner
from src.mce.pcs.mission_pcs import MissionPCS
from src.capability.profile import CapabilityProfile
from src.mce.llm.advisor import MissionAdvisor
from src.governance.audit_logger import AuditLogger

def _emit_mission_event(db, **kwargs):
    """
    Persist a mission event to the DB AND mirror it to the C2 dispatcher.

    Mirrors MCEService._log_event for the pre-execution events that the
    route layer logs directly (approval_requested, policy_evaluated,
    plan_validated, mission_approved, mission_denied). Without this,
    a defence customer's commander sees a mission only when it starts
    executing — not when it is proposed.
    """
    evt = MissionEvent(**kwargs)
    db.add(evt)
    db.commit()
    try:
        from src.c2 import C2Event, c2_dispatcher
        c2_dispatcher.dispatch_async(C2Event.from_mission_event(
            mission_id=kwargs.get("mission_id"),
            event_type=kwargs.get("event_type", "unknown"),
            actor=kwargs.get("actor"),
            details=kwargs.get("details") or {},
        ))
    except Exception:
        pass
    return evt


logger = logging.getLogger(__name__)

router = APIRouter()
planner = MissionHTNPlanner()
pcs = MissionPCS()
advisor = MissionAdvisor()


def _mission_for_user(db: Session, mission_id: str, user: User):
    """Load only a mission in the caller's tenant; permit legacy rows only to their owner."""
    q = db.query(Mission).filter(Mission.id == mission_id)
    if user.tenant_id:
        q = q.filter(
            (Mission.tenant_id == user.tenant_id)
            | ((Mission.tenant_id.is_(None)) & (Mission.created_by == user.username))
        )
    else:
        q = q.filter(Mission.created_by == user.username)
    mission = q.first()
    if mission is None:
        raise HTTPException(404, "Mission not found")
    return mission


def _require_mission_control(mission: Mission, user: User) -> None:
    if user.role not in ("admin", "approver", "commander") and mission.created_by != user.username:
        raise HTTPException(403, "Insufficient permissions for this mission")


from pydantic import Field, field_validator
from src.util.time import utcnow


class MissionCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    objective: str = Field(..., min_length=3, max_length=1000)
    mission_type: Optional[str] = Field(
        None,
        pattern="^(inspect|patrol|search|deliver|perimeter|grid_scan|waypoint_list|survey|response|custom)$",
    )
    parameters: Optional[Dict[str, Any]] = None
    vehicle_id: Optional[str] = Field(None, max_length=64)     # legacy single-vehicle
    vehicle_ids: Optional[List[str]] = Field(None)              # multi-vehicle
    constraints: Optional[Dict[str, Any]] = None
    use_llm: bool = True
    # Governed override: an admin may create a mission that fails PCS
    # validation, but only with a recorded reason.
    pcs_override: bool = False
    pcs_override_reason: Optional[str] = Field(None, max_length=500)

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


# Violations that are advisory rather than blocking. Everything else
# (altitude, geofence, battery, health, weather, airspace, capability)
# blocks approval and execution unless an admin records an override.
_PCS_SOFT_VIOLATIONS = ("Mission requires daylight",)


def _pcs_blocking(result: Dict[str, Any]) -> List[str]:
    return [
        v for v in (result.get("violations") or [])
        if not str(v).startswith(_PCS_SOFT_VIOLATIONS)
    ]


def _assigned_vehicle_telemetry(vehicle_id: str) -> Dict[str, Any]:
    """
    Load and gate one assigned vehicle.

    Every vehicle in a multi-vehicle mission is checked, not only the
    first: a failed or low-battery wingman must not be accepted just
    because the primary airframe is healthy.
    """
    vehicle = simulation_manager.get_vehicle(vehicle_id)
    if vehicle is None:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")

    if getattr(vehicle, "status", None) == "failed":
        raise HTTPException(
            422,
            detail={
                "message": "Vehicle is in a failed state and cannot accept a mission",
                "vehicle_id": vehicle_id,
                "hint": "Reset the vehicle on the Vehicles page before assigning it.",
            },
        )

    try:
        telemetry = vehicle.telemetry()
    except Exception as e:
        raise HTTPException(
            422,
            detail={
                "message": f"Telemetry unavailable for vehicle {vehicle_id}: {e}",
                "vehicle_id": vehicle_id,
                "violations": [],
            },
        )

    current_battery = float(telemetry.get("battery", 100.0))
    vehicle_min = float(settings.VEHICLE_MIN_BATTERY_PCT)
    if current_battery < vehicle_min:
        raise HTTPException(
            422,
            detail={
                "message": "Vehicle battery too low to accept a mission",
                "vehicle_id": vehicle_id,
                "current_battery_pct": round(current_battery, 1),
                "required_minimum_pct": vehicle_min,
                "hint": (
                    f"Charge or swap the vehicle before creating a mission. "
                    f"Current: {current_battery:.1f}%, required: {vehicle_min:.1f}%. "
                    f"The vehicle minimum exists so any accepted mission has "
                    f"enough margin for unexpected conditions."
                ),
            },
        )
    return telemetry


def _pcs_gate(mission: Mission, allow_override: bool = True) -> None:
    """Re-run the PCS and refuse the transition on blocking violations."""
    from src.capability.profile import CapabilityProfile

    vehicle_ids = mission.assigned_vehicles or []
    vid = vehicle_ids[0] if vehicle_ids else None
    vehicle = simulation_manager.get_vehicle(vid) if vid else None
    if vehicle is None:
        raise HTTPException(
            422, detail={"message": f"Vehicle {vid} is not available", "violations": []}
        )

    # Gate every assigned vehicle; the PCS itself runs against the
    # primary airframe's telemetry and capability profile.
    for assigned_vid in vehicle_ids:
        _assigned_vehicle_telemetry(assigned_vid)

    profile = None
    try:
        profile = CapabilityProfile.from_dict(
            getattr(vehicle, "capabilities", None) or {}
        )
    except Exception:
        profile = None

    try:
        telemetry = vehicle.telemetry()
    except Exception as e:
        raise HTTPException(422, detail={"message": f"Telemetry unavailable: {e}", "violations": []})

    verdict = pcs.validate_plan(
        mission.plan or [], mission.constraints or {}, telemetry,
        capability_profile=profile,
    )
    blocking = _pcs_blocking(verdict)
    override = (mission.constraints or {}).get("_pcs_override") if allow_override else None
    if blocking and not override:
        raise HTTPException(
            422,
            detail={
                "message": "Plan violates mission constraints",
                "violations": blocking,
            },
        )


@router.post("/missions")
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

    # Validate every assigned vehicle and apply the defence-grade battery
    # gate to each one (not just the primary airframe).
    primary_telemetry = None
    for vid in vehicle_ids:
        telemetry_for_vehicle = _assigned_vehicle_telemetry(vid)
        if primary_telemetry is None:
            primary_telemetry = telemetry_for_vehicle

    telemetry = primary_telemetry

    # 4. PCS validation
    constraints = req.constraints or {
        "max_altitude": 120.0,
        "geofence": {"min_x": -500, "max_x": 500, "min_y": -500, "max_y": 500},
        "min_battery_reserve_pct": settings.MISSION_MIN_BATTERY_RESERVE_PCT,
        "battery_capacity_wh": 0.0,   # placeholder; overwritten by vehicle profile
    }

    # Load the assigned vehicle's capability profile so the PCS can
    # reject infeasible tasks at plan time (fixed-wing cannot hover,
    # tower cannot navigate).
    capability_profile = None
    try:
        primary_vehicle = simulation_manager.get_vehicle(vehicle_ids[0])
        if primary_vehicle is not None:
            raw_caps = getattr(primary_vehicle, "capabilities", None) or {}
            capability_profile = CapabilityProfile.from_dict(raw_caps)
    except Exception:
        capability_profile = None

    # The per-vehicle battery gate already ran in step 3. Only attach the
    # capacity so the PCS can compute the mission energy budget here.
    if capability_profile is not None:
        constraints["battery_capacity_wh"] = capability_profile.battery_capacity_wh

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

    pcs_result = pcs.validate_plan(plan, constraints, telemetry, capability_profile=capability_profile)

    # 4b. Enforce the PCS verdict. Previously the result was logged and
    # discarded, so an infeasible plan could still be approved and flown.
    constraints["_pcs"] = {
        "valid": pcs_result.get("valid"),
        "violations": pcs_result.get("violations", []),
        "warnings": pcs_result.get("warnings", []),
        "checked_at": utcnow().isoformat(),
    }
    blocking = _pcs_blocking(pcs_result)
    if blocking:
        if not req.pcs_override:
            raise HTTPException(
                422,
                detail={
                    "message": "Plan violates mission constraints",
                    "violations": blocking,
                },
            )
        if current_user.role != "admin":
            raise HTTPException(403, "Only an admin may override PCS violations")
        reason = (req.pcs_override_reason or "").strip()
        if len(reason) < 10:
            raise HTTPException(
                422, "pcs_override_reason is required (minimum 10 characters)"
            )
        constraints["_pcs_override"] = {
            "by": current_user.username,
            "reason": reason,
            "at": utcnow().isoformat(),
            "violations": blocking,
        }
        AuditLogger.log("MISSION_PCS_OVERRIDE", {
            "mission_name": req.name,
            "by": current_user.username,
            "reason": reason,
            "violations": blocking,
        })

    # 5. Evaluate mission policy (risk + approval requirement)
    policy_result = mission_policy_service.evaluate(
        mission_type=mission_type,
        plan=plan,
        constraints=constraints,
        vehicle_telemetry=telemetry,
    )

    # 5b. Explicit authorization tier. A caller may request a tier in
    # constraints (e.g. 6 for a kinetic-authorized sortie); the tier must
    # be granted by an admin/commander and it dictates who must sign.
    required_signatures = 1
    required_roles = list(policy_result["approver_roles"])
    tier_override = None
    raw_tier = (req.constraints or {}).get("authorization_tier")
    if raw_tier is not None:
        try:
            tier_override = int(raw_tier)
        except (TypeError, ValueError):
            raise HTTPException(422, "authorization_tier must be an integer 0-7")
        if not 0 <= tier_override <= 7:
            raise HTTPException(422, "authorization_tier must be between 0 and 7")
        if tier_override >= 5 and current_user.role not in ("admin", "commander"):
            raise HTTPException(
                403, "Only an admin or commander may request authorization tier >= 5"
            )
        if tier_override >= 6:
            required_signatures = max(1, int(settings.TIER6_REQUIRED_SIGNATURES))
            required_roles = ["commander"]
        elif tier_override == 5:
            required_signatures, required_roles = 1, ["commander"]
        elif tier_override == 4:
            required_signatures, required_roles = 1, ["approver"]
        policy_result["approver_roles"] = required_roles
        policy_result["authorization_tier"] = tier_override
        policy_result["required_signatures"] = required_signatures
        AuditLogger.log("MISSION_TIER_REQUESTED", {
            "mission_name": req.name,
            "tier": tier_override,
            "by": current_user.username,
            "required_signatures": required_signatures,
            "required_roles": required_roles,
        })

    requires_approval = policy_result["requires_approval"] or (
        tier_override is not None and tier_override >= 4
    )

    # Decide initial mission state based on policy
    if requires_approval:
        initial_state = MissionState.AWAITING_APPROVAL
    else:
        initial_state = MissionState.APPROVED
        AuditLogger.log("MISSION_AUTO_APPROVED", {
            "mission_name": req.name,
            "risk_level": policy_result["risk_level"],
            "reasons": policy_result["reasons"],
        })

    # 6. Persist mission
    mission = Mission(
        id=str(uuid.uuid4()),
        name=req.name,
        mission_type=MissionType(mission_type) if mission_type in [m.value for m in MissionType] else MissionType.CUSTOM,
        objective=req.objective,
        state=initial_state,
        plan=plan,
        constraints=constraints,
        assigned_vehicles=vehicle_ids,
        created_by=current_user.username,
        tenant_id=current_user.tenant_id,
    )
    db.add(mission)
    db.commit()
    db.refresh(mission)

    # 7. If approval is required, create the linked ApprovalRequest
    approval_request_id = None
    if requires_approval:
        approval_request_id = str(uuid.uuid4())
        approval = ApprovalRequest(
            request_id=approval_request_id,
            requester_id=current_user.id,
            action_type="mission_launch",
            action_details={
                "mission_id": mission.id,
                "mission_name": mission.name,
                "risk_level": policy_result["risk_level"],
                "reasons": policy_result["reasons"],
                "approver_roles": required_roles,
                "tier": tier_override,
            },
            status=ApprovalStatus.PENDING,
            required_signatures=required_signatures,
            required_roles=required_roles,
        )
        db.add(approval)
        db.commit()

        # Emit event so the mission timeline shows why it's waiting
        _emit_mission_event(db,
            mission_id=mission.id,
            event_type="approval_requested",
            actor="system",
            details={
                "approval_request_id": approval_request_id,
                "risk_level": policy_result["risk_level"],
                "reasons": policy_result["reasons"],
                "tier": tier_override,
                "required_signatures": required_signatures,
                "required_roles": required_roles,
            },
        )

    # Also record the policy evaluation as a mission event
    _emit_mission_event(db,
        mission_id=mission.id,
        event_type="policy_evaluated",
        actor="system",
        details=policy_result,
    )

    # Store the PCS result as an event
    _emit_mission_event(
        db,
        mission_id=mission.id,
        event_type="plan_validated",
        actor="system",
        details=pcs_result,
    )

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

    return {
        "id": mission.id,
        "name": mission.name,
        "state": mission.state.value,
        "mission_type": mission.mission_type.value,
        "objective": mission.objective,
        "assigned_vehicles": mission.assigned_vehicles,
        "created_at": mission.created_at.isoformat() if mission.created_at else "",
        "policy": policy_result,
        "approval_request_id": approval_request_id,
    }


@router.get("/missions/{mission_id}/plan")
async def get_mission_plan(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = _mission_for_user(db, mission_id, current_user)
    return {"mission_id": mission.id, "plan": mission.plan, "state": mission.state.value}


@router.post("/missions/{mission_id}/approve")
async def approve_mission(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = _mission_for_user(db, mission_id, current_user)
    if mission.state != MissionState.AWAITING_APPROVAL:
        raise HTTPException(400, f"Mission is not awaiting approval (state={mission.state.value})")

    # Find the linked ApprovalRequest (if any)
    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.action_type == "mission_launch",
            ApprovalRequest.status == ApprovalStatus.PENDING,
        )
        .all()
    )
    linked = None
    for a in approval:
        if (a.action_details or {}).get("mission_id") == mission_id:
            linked = a
            break

    # Enforce role requirements and the multi-signature policy.
    from backend.approval_agent import ApprovalService

    required_roles = ["admin", "approver"]
    if linked:
        required_roles = list(
            linked.required_roles
            or (linked.action_details or {}).get("approver_roles")
            or required_roles
        )
    if current_user.role not in required_roles:
        raise HTTPException(
            403,
            f"This mission requires one of these roles: {required_roles}",
        )

    is_requester = (
        mission.created_by == current_user.username
        or (linked and linked.requester_id == current_user.id)
    )
    tier = (linked.action_details or {}).get("tier") if linked else None
    self_sign_allowed = tier is not None and int(tier) <= 4
    # Tier 5-6 always need a distinct signer. Lower tiers may self-sign when
    # the request is a reactive response; legacy missions keep the
    # requester/approver separation (with the local dev escape hatch).
    if is_requester and not self_sign_allowed and not (
        settings.DEBUG and current_user.role == "admin" and tier is None
    ):
        raise HTTPException(403, "The mission creator/requester cannot approve their own mission")

    # Re-validate before approving: battery and vehicle state may have
    # changed while the mission sat in the approval queue.
    _pcs_gate(mission)

    if linked:
        service = ApprovalService(db, current_user)
        try:
            linked = service.sign(linked.request_id, "approve")
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        progress = service.signature_progress(linked)
    else:
        progress = {
            "required_signatures": 1,
            "signatures_collected": 1,
            "required_roles": required_roles,
            "signers": [current_user.id],
        }

    # Record this signature on the decision chain even when the request
    # still needs more signatures.
    try:
        chains = decision_audit_service.list_chains(
            db=db, mission_id=mission.id, limit=5,
        )
        for chain in chains["items"]:
            if not decision_audit_service.is_closed(db, chain["decision_id"]):
                decision_audit_service.append_node(
                    db=db,
                    decision_id=chain["decision_id"],
                    node_type=NODE_APPROVAL,
                    summary=(
                        f"Signed by {current_user.username} ({current_user.role}) "
                        f"- {progress['signatures_collected']}/{progress['required_signatures']}"
                    ),
                    payload={
                        "approver": current_user.username,
                        "role": current_user.role,
                        "approval_request_id": linked.request_id if linked else None,
                        "signed_at": utcnow().isoformat(),
                        **progress,
                    },
                    actor=current_user.username,
                )
    except Exception:
        logger.exception("Failed to append approval node")

    # Not enough signatures yet: the mission stays awaiting approval.
    if linked and linked.status == ApprovalStatus.PENDING:
        return {
            "ok": True,
            "state": mission.state.value,
            "status": "pending_signatures",
            "approval_request_id": linked.request_id,
            **progress,
        }

    # Transition the mission
    mission.state = MissionState.APPROVED
    mission.approved_by = current_user.username
    db.commit()

    _emit_mission_event(db,
        mission_id=mission.id,
        event_type="mission_approved",
        actor=current_user.username,
        details={
            "approval_request_id": linked.request_id if linked else None,
            "signatures_collected": progress["signatures_collected"],
            "required_signatures": progress["required_signatures"],
        },
    )

    AuditLogger.log("MISSION_APPROVED", {
        "mission_id": mission.id,
        "approved_by": current_user.username,
        "approval_request_id": linked.request_id if linked else None,
        "signatures_collected": progress["signatures_collected"],
        "required_signatures": progress["required_signatures"],
    })

    return {
        "ok": True,
        "state": mission.state.value,
        "approval_request_id": linked.request_id if linked else None,
        **progress,
    }


@router.post("/missions/{mission_id}/execute")
async def execute_mission(
    mission_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Execute an approved mission using the authenticated Authorization token."""
    mission = _mission_for_user(db, mission_id, current_user)
    _require_mission_control(mission, current_user)
    if mission.state != MissionState.APPROVED:
        raise HTTPException(400, f"Mission must be APPROVED first (state={mission.state.value})")

    conflicts = mce_service.lock_conflicts(mission.assigned_vehicles or [])
    if conflicts:
        raise HTTPException(
            409,
            detail={
                "message": "Vehicle already committed to another mission",
                "conflicts": conflicts,
            },
        )

    _pcs_gate(mission)

    token = request.headers.get("authorization", "")
    if not token.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required")
    started = mce_service.start_mission(mission_id, token)
    if not started:
        raise HTTPException(
            409, "Mission could not start (already running or vehicle is locked)"
        )

    return {"ok": True, "message": "Mission execution started"}


@router.post("/missions/{mission_id}/pause")
async def pause_mission(
    mission_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    mission = _mission_for_user(db, mission_id, current_user)
    _require_mission_control(mission, current_user)
    if mission.state != MissionState.EXECUTING:
        raise HTTPException(
            400, f"Only an executing mission can be paused (state={mission.state.value})"
        )

    # State first so the UI reflects it immediately; the executor checks
    # the pause flag inside its telemetry loop and holds position.
    mission.state = MissionState.PAUSED
    db.commit()
    mce_service.pause_mission(mission_id)
    _emit_mission_event(
        db,
        mission_id=mission.id,
        event_type="mission_paused",
        actor=current_user.username,
        details={"state": "paused"},
    )
    for vid in (mission.assigned_vehicles or []):
        try:
            v = simulation_manager.get_vehicle(vid)
            if v:
                v.command("hover", {})
        except Exception:
            logger.debug("hover on pause failed for %s", vid, exc_info=True)
    return {"ok": True, "state": mission.state.value}


@router.post("/missions/{mission_id}/resume")
async def resume_mission(
    mission_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    mission = _mission_for_user(db, mission_id, current_user)
    _require_mission_control(mission, current_user)
    if mission.state != MissionState.PAUSED:
        raise HTTPException(
            400, f"Only a paused mission can be resumed (state={mission.state.value})"
        )
    mission.state = MissionState.EXECUTING
    db.commit()
    mce_service.resume_mission(mission_id)
    _emit_mission_event(
        db,
        mission_id=mission.id,
        event_type="mission_resumed",
        actor=current_user.username,
        details={"state": "executing"},
    )
    return {"ok": True, "state": mission.state.value}


@router.post("/missions/{mission_id}/abort")
async def abort_mission(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = _mission_for_user(db, mission_id, current_user)
    _require_mission_control(mission, current_user)

    terminal = (MissionState.COMPLETED, MissionState.FAILED, MissionState.ABORTED)
    if mission.state in terminal:
        raise HTTPException(
            400, f"Mission is already terminal (state={mission.state.value})"
        )

    # Update the DB and set the in-memory abort flag
    result = mce_service.abort_and_update_state(mission_id)

    # Send abort to all vehicles (best-effort, non-blocking)
    try:
        for vid in (mission.assigned_vehicles or []):
            try:
                v = simulation_manager.get_vehicle(vid)
                if v:
                    v.command("abort", {})
            except Exception:
                logger.exception("Immediate abort command failed for %s", vid)
    except Exception:
        pass

    if "error" in result:
        raise HTTPException(500, result["error"])

    return {
        "ok": True,
        "state": result.get("new_state"),
        "previous_state": result.get("previous_state"),
    }


@router.get("/missions")
async def list_missions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    tenant: TenantContext = Depends(get_tenant),
):
    """
    List missions scoped to the caller's tenant.

    Rows with a tenant id are scoped to that tenant. Legacy unassigned
    rows remain visible only to their creator.
    """
    q = db.query(Mission)
    if tenant.tenant_id is not None:
        q = q.filter(
            (Mission.tenant_id == tenant.tenant_id)
            | ((Mission.tenant_id.is_(None)) & (Mission.created_by == current_user.username))
        )
    else:
        q = q.filter(Mission.created_by == current_user.username)
    missions = q.order_by(Mission.created_at.desc()).limit(50).all()
    return [
        {
            "id": m.id,
            "name": m.name,
            "state": m.state.value,
            "mission_type": m.mission_type.value,
            "created_at": m.created_at.isoformat() if m.created_at else None,
            "tenant_id": m.tenant_id,
        }
        for m in missions
    ]


@router.get("/missions/{mission_id}")
async def get_mission(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = _mission_for_user(db, mission_id, current_user)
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
    _mission_for_user(db, mission_id, current_user)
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


@router.websocket("/missions/{mission_id}/ws")
async def mission_events_ws(websocket: WebSocket, mission_id: str, ticket: str = Query(...)):
    """Stream mission events live. Connect with ?ticket=<one-time-ticket>."""
    from backend.services.ws_ticket_service import ws_ticket_service
    username = ws_ticket_service.consume(ticket)
    if not username:
        await websocket.close(code=1008)  # policy violation
        return

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user or not user.is_active:
            await websocket.close(code=1008)
            return
        try:
            _mission_for_user(db, mission_id, user)
        except HTTPException:
            await websocket.close(code=1008)
            return
        await websocket.accept()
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

            mission = _mission_for_user(db, mission_id, user)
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

class DenyBody(BaseModel):
    reason: str = "Denied by operator"


@router.post("/missions/{mission_id}/deny")
async def deny_mission(
    mission_id: str,
    body: Optional[DenyBody] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = _mission_for_user(db, mission_id, current_user)
    reason = (body.reason if body else None) or "Denied by operator"
    if mission.state != MissionState.AWAITING_APPROVAL:
        raise HTTPException(400, f"Mission is not awaiting approval (state={mission.state.value})")

    # Resolve the linked ApprovalRequest
    linked = None
    for a in db.query(ApprovalRequest).filter(
        ApprovalRequest.action_type == "mission_launch",
        ApprovalRequest.status == ApprovalStatus.PENDING,
    ).all():
        if (a.action_details or {}).get("mission_id") == mission_id:
            linked = a
            break

    required_roles = ["admin", "approver"]
    if linked:
        required_roles = list(
            linked.required_roles
            or (linked.action_details or {}).get("approver_roles")
            or required_roles
        )
    if current_user.role not in required_roles:
        raise HTTPException(403, f"Requires one of: {required_roles}")

    is_requester = (
        mission.created_by == current_user.username
        or (linked and linked.requester_id == current_user.id)
    )
    tier = (linked.action_details or {}).get("tier") if linked else None
    self_sign_allowed = tier is not None and int(tier) <= 4
    if is_requester and not self_sign_allowed:
        raise HTTPException(403, "The mission creator/requester cannot deny their own mission")

    if linked:
        from backend.approval_agent import ApprovalService
        try:
            ApprovalService(db, current_user).sign(linked.request_id, "deny", reason)
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        db.refresh(linked)

    mission.state = MissionState.ABORTED
    mission.error_message = f"Denied: {reason}"
    db.commit()

    _emit_mission_event(db,
        mission_id=mission.id,
        event_type="mission_denied",
        actor=current_user.username,
        details={"reason": reason},
    )

    AuditLogger.log("MISSION_DENIED", {"mission_id": mission.id, "reason": reason})

    # Close any open decision chains with the deny outcome
    try:
        chains = decision_audit_service.list_chains(
            db=db, mission_id=mission.id, limit=5,
        )
        for chain in chains["items"]:
            if not decision_audit_service.is_closed(db, chain["decision_id"]):
                decision_audit_service.close_chain(
                    db=db,
                    decision_id=chain["decision_id"],
                    summary=f"Mission denied: {reason}",
                    payload={
                        "final_state": "aborted",
                        "denied_by": current_user.username,
                        "reason": reason,
                    },
                    actor=current_user.username,
                )
    except Exception:
        logger.exception("Failed to close decision chain on deny")

    return {"ok": True, "state": mission.state.value}

# ---------------------------------------------------------------------------
# Mission replay / debrief
# ---------------------------------------------------------------------------
@router.get("/missions/{mission_id}/replay")
async def get_mission_replay(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Return the full event stream, a summary, and an ordered position track
    for a completed (or in-flight) mission.
    """
    mission = _mission_for_user(db, mission_id, current_user)

    events = (
        db.query(MissionEvent)
        .filter(MissionEvent.mission_id == mission_id)
        .order_by(MissionEvent.timestamp.asc())
        .all()
    )

    # Extract position samples for the track
    samples = []
    for e in events:
        if e.event_type != "position_sample":
            continue
        d = e.details or {}
        samples.append({
            "timestamp": e.timestamp.isoformat() if e.timestamp else None,
            "lat": d.get("lat"),
            "lng": d.get("lng"),
            "x": d.get("x"),
            "y": d.get("y"),
            "z": d.get("z"),
            "battery": d.get("battery"),
            "status": d.get("status"),
            "vehicle_id": d.get("vehicle_id"),
        })

    # Summary computations
    import math

    def haversine(lat1, lng1, lat2, lng2):
        R = 6371000.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * R * math.asin(math.sqrt(a))

    distance_m = 0.0
    prev = None
    alts = []
    batteries = []
    for s in samples:
        z = s.get("z")
        b = s.get("battery")
        if z is not None:
            alts.append(float(z))
        if b is not None:
            batteries.append(float(b))
        lat, lng = s.get("lat"), s.get("lng")
        if lat is not None and lng is not None:
            if prev:
                distance_m += haversine(prev[0], prev[1], lat, lng)
            prev = (lat, lng)

    duration_s = 0.0
    if mission.started_at and mission.completed_at:
        duration_s = (mission.completed_at - mission.started_at).total_seconds()
    elif mission.started_at:
        from datetime import datetime as _dt
        duration_s = (_dt.utcnow() - mission.started_at.replace(tzinfo=None)).total_seconds()

    tasks_started = sum(1 for e in events if e.event_type == "task_start")
    tasks_ended = sum(1 for e in events if e.event_type == "task_end")

    return {
        "mission": {
            "id": mission.id,
            "name": mission.name,
            "state": mission.state.value,
            "mission_type": mission.mission_type.value,
            "objective": mission.objective,
            "assigned_vehicles": mission.assigned_vehicles or [],
            "created_at": mission.created_at.isoformat() if mission.created_at else None,
            "started_at": mission.started_at.isoformat() if mission.started_at else None,
            "completed_at": mission.completed_at.isoformat() if mission.completed_at else None,
            "error_message": mission.error_message,
        },
        "events": [
            {
                "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                "event_type": e.event_type,
                "actor": e.actor,
                "details": e.details or {},
            }
            for e in events
        ],
        "track": samples,
        "summary": {
            "duration_s": round(duration_s, 1),
            "distance_m": round(distance_m, 1),
            "max_altitude_m": round(max(alts), 1) if alts else None,
            "min_battery_pct": round(min(batteries), 1) if batteries else None,
            "sample_count": len(samples),
            "task_count": tasks_started,
            "completed_tasks": tasks_ended,
            "final_state": mission.state.value,
            "event_count": len(events),
        },
    }

# ---------------------------------------------------------------------------
# Fleet allocation view
# ---------------------------------------------------------------------------
@router.get("/missions/{mission_id}/allocation")
async def get_mission_allocation(
    mission_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Show which vehicle is executing which tasks for a mission.
    Combines the persisted MissionTask rows with the assignment groups.
    """
    mission = _mission_for_user(db, mission_id, current_user)

    tasks = (
        db.query(MissionTask)
        .filter(MissionTask.mission_id == mission_id)
        .order_by(MissionTask.order_index.asc())
        .all()
    )

    # Group tasks by the vehicle_id stamped in the task_start event
    from backend.models import MissionEventV2 as MissionEvent

    events = (
        db.query(MissionEvent)
        .filter(MissionEvent.mission_id == mission_id)
        .order_by(MissionEvent.timestamp.asc())
        .all()
    )

    # Map task_id -> vehicle_id from task_start events
    task_vehicle_map = {}
    for e in events:
        if e.event_type == "task_start":
            d = e.details or {}
            tid = d.get("task_id")
            vid = d.get("vehicle_id")
            if tid and vid and tid not in task_vehicle_map:
                task_vehicle_map[tid] = vid

    groups: dict = {}
    for t in tasks:
        vid = task_vehicle_map.get(t.id, "unassigned")
        groups.setdefault(vid, []).append({
            "task_id": t.id,
            "task_type": t.task_type,
            "order_index": t.order_index,
            "state": t.state.value,
            "parameters": t.parameters or {},
        })

    # Reassignment events
    reassignments = [
        {"timestamp": e.timestamp.isoformat() if e.timestamp else None,
         "details": e.details or {}}
        for e in events
        if e.event_type in ("fleet_allocated", "fleet_reallocated", "reassignment_failed")
    ]

    return {
        "mission_id": mission_id,
        "assigned_vehicles": mission.assigned_vehicles or [],
        "groups": groups,
        "reassignments": reassignments,
    }

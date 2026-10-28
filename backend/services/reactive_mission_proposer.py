"""
ReactiveMissionProposer — turns a perception event into a governed mission.

Flow:
    1. Fetch the PerceptionEvent.
    2. Re-run the Understanding assessment with fresh context.
    3. Evaluate the Digital ROE for the current policy.
    4. If tier >= 2 (i.e. anything beyond observe/report), create a
       `response` mission via the HTN planner and the existing mission
       pipeline.
    5. Emit a ReactiveMissionProposal record (in-memory, not persisted —
       this is a returned object, not a DB row).

Does NOT execute anything. Does NOT bypass PCS validation or approval.
The mission it creates is subject to the normal governance pipeline.
"""

import logging
import uuid
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from backend.models import (
    MissionV2 as Mission,
    MissionEventV2 as MissionEvent,
    MissionState,
    MissionType,
    User,
    ApprovalRequest,
    ApprovalStatus,
)
from backend.config import settings
from backend.services.geo_service import geo_service
from backend.services.perception_service import perception_service
from backend.services.understanding_service import understanding_service
from backend.services.reaction_policy_service import (
    reaction_policy_service,
    ReactionPolicyServiceError,
)
from backend.services.decision_audit_service import (
    decision_audit_service,
    NODE_PERCEPTION,
    NODE_ASSESSMENT,
    NODE_POLICY,
    NODE_PLAN,
    NODE_PCS,
    NODE_APPROVAL,
    NODE_OUTCOME,
)
from src.mce.htn.mission_planner import MissionHTNPlanner
from src.mce.pcs.mission_pcs import MissionPCS
from src.capability.profile import CapabilityProfile
from src.governance.audit_logger import AuditLogger

logger = logging.getLogger("reactive.proposer")


class ReactiveMissionProposerError(Exception):
    pass


class ReactiveMissionProposer:
    def __init__(self):
        self.planner = MissionHTNPlanner()
        self.pcs = MissionPCS()

    def propose(
        self,
        db: Session,
        event_id: str,
        policy_name: str = "critical_infrastructure",
        context: Optional[Dict[str, Any]] = None,
        current_user: Optional[User] = None,
        default_vehicle_id: Optional[str] = None,
        default_standoff_m: float = 30.0,
        default_loiter_s: int = 20,
        default_cruise_alt: float = 25.0,
    ) -> Dict[str, Any]:
        """
        Propose a governed response for a given perception event.

        Returns a dict with:
          - event_id
          - assessment   (Understanding output)
          - proposal     (ReactionPolicy output)
          - mission      (mission dict, or None if tier < 2)
          - requires_operator_attention (bool)
          - reasons      (list of str)
        """
        # 1. Fetch the event
        event = perception_service.get(db, event_id)
        if not event:
            raise ReactiveMissionProposerError(f"Event {event_id} not found")

        # Merge contexts. Precedence:
        #   1. Caller-supplied context (highest — operator knows best)
        #   2. Context stored on the event at ingest time
        # This prevents the reclassification bug where re-assessment
        # without context silently downgraded events to "benign".
        stored_ctx = {}
        try:
            stored_ctx = (event.details or {}).get("assessment_context") or {}
        except Exception:
            stored_ctx = {}

        merged_ctx = {**stored_ctx, **(context or {})}
        # Alias for code paths that still reference `ctx` directly.
        ctx = merged_ctx

        # 2. Assess with merged context
        assessment = understanding_service.assess(event, context=merged_ctx)

        # 3. Evaluate policy. Enabling auto-approval is also what activates
        # the policy's standing-authority ceiling: the ceiling alone is a
        # declaration, not a licence to fly without a human.
        policy_ctx = dict(ctx)
        if settings.AUTO_APPROVE_WITHIN_STANDING_AUTHORITY:
            policy_ctx["standing_authorization_active"] = True
        try:
            proposal = reaction_policy_service.evaluate(
                threat_level=assessment["threat_level"],
                policy_name=policy_name,
                context=policy_ctx,
            )
        except ReactionPolicyServiceError as e:
            raise ReactiveMissionProposerError(str(e))

        # Persist the assessment back onto the event
        perception_service.set_threat(
            db, event.id,
            assessment["threat_level"],
            assessment["threat_score"],
        )

        # Start a decision audit chain for this response
        try:
            first = decision_audit_service.start_chain(
                db=db,
                node_type=NODE_PERCEPTION,
                summary=f"Detection: {event.object_class} from {event.sensor_id}",
                payload={
                    "sensor_id": event.sensor_id,
                    "sensor_type": event.sensor_type,
                    "object_class": event.object_class,
                    "confidence": event.confidence,
                },
                perception_event_id=event.id,
            )
            decision_id = first.decision_id
        except Exception:
            logger.exception("Failed to start decision chain")
            decision_id = None

        if decision_id:
            try:
                decision_audit_service.append_node(
                    db=db, decision_id=decision_id, node_type=NODE_ASSESSMENT,
                    summary=f"Assessed {assessment['threat_level']} ({assessment['threat_score']})",
                    payload=assessment,
                )
                decision_audit_service.append_node(
                    db=db, decision_id=decision_id, node_type=NODE_POLICY,
                    summary=f"Policy '{proposal['policy_name']}' -> tier {proposal['tier']} ({proposal['tier_name']})",
                    payload=proposal,
                )
            except Exception:
                logger.exception("Failed to append assessment/policy nodes")

            # Phase 9.4 — link this chain to the track that owns the event
            try:
                from backend.services.track_service import track_service
                track_service.correlate_chain(decision_id, event_id=event.id)
            except Exception:
                logger.exception("Failed to correlate chain to track")

        # 4. If the proposal is tier 0 or 1, no mission is created
        if proposal["tier"] < 2:
            AuditLogger.log("REACTIVE_PROPOSAL_LOW_TIER", {
                "event_id": event.id,
                "tier": proposal["tier"],
                "tier_name": proposal["tier_name"],
            })
            return {
                "event_id": event.id,
                "assessment": assessment,
                "proposal": proposal,
                "mission": None,
                "requires_operator_attention": assessment["requires_operator_attention"],
                "reasons": proposal["reasons"] + assessment["reasons"],
            }

        # 5. Tier >= 2: build a response mission
        if not default_vehicle_id:
            raise ReactiveMissionProposerError(
                "default_vehicle_id is required for tier >= 2 responses"
            )

        # The ROE names an action ("intercept_non_kinetic", "contain", ...)
        # but the response template can only fly an observe/loiter sortie.
        # Record both so an approver is never told an effector will fire
        # when none is planned.
        requested_action = proposal["action"]
        planned_action, action_note = self._planned_action(proposal)
        initiator = current_user.username if current_user else "perception_watcher"

        # Determine the target position from the event. An event with no
        # fix is rejected rather than guessed; close the chain so the
        # rejection is as auditable as an approval.
        try:
            target, target_source = self._resolve_target(event)
        except ReactiveMissionProposerError as e:
            if decision_id:
                try:
                    decision_audit_service.close_chain(
                        db=db, decision_id=decision_id,
                        summary="Response rejected: no position fix",
                        payload={"rejected": "no_position_fix", "reason": str(e)},
                    )
                except Exception:
                    logger.exception("Failed to close chain on missing position fix")
            raise

        params = {
            "response_action": planned_action,
            "requested_action": requested_action,
            "planned_action": planned_action,
            "action_note": action_note,
            "target": target,
            "standoff_m": default_standoff_m,
            "loiter_seconds": default_loiter_s,
            "cruise_alt": default_cruise_alt,
            "approach_heading_deg": 0.0,
        }

        plan = self.planner.plan("response", f"Response to event {event.id}", params)

        if decision_id:
            try:
                tasks_summary = [
                    {
                        "order_index": t.get("order_index"),
                        "task_type": t.get("task_type"),
                        "parameters": t.get("parameters"),
                    }
                    for t in plan
                ]
                decision_audit_service.append_node(
                    db=db, decision_id=decision_id, node_type=NODE_PLAN,
                    summary=(
                        f"HTN planned {len(plan)} tasks to "
                        f"({target['x']:.1f}, {target['y']:.1f}) [{target_source}], "
                        f"action={planned_action}"
                    ),
                    payload={
                        "task_count": len(plan),
                        "tasks": tasks_summary,
                        "target": target,
                        "target_source": target_source,
                        "requested_by": initiator,
                        "requested_action": requested_action,
                        "planned_action": planned_action,
                        "action_note": action_note,
                    },
                )
            except Exception:
                logger.exception("Failed to append plan node")

        # PCS validation (existing pipeline — same as any other mission)
        telemetry = self._vehicle_telemetry(default_vehicle_id)
        constraints = {
            "max_altitude": 120.0,
            "geofence": {"min_x": -500, "max_x": 500, "min_y": -500, "max_y": 500},
            "min_battery_reserve_pct": 20.0,
            "battery_capacity_wh": 100.0,
            "mission_type": "response",
            # Phase 7 — propagate the tier from the reaction policy so
            # the PCS can validate effector authorizations.
            "authorization_tier": int(proposal["tier"]),
            "target_class": str(event.object_class or "unknown").lower(),
        }
        # Load the assigned vehicle's capability profile
        capability_profile = None
        try:
            from backend.services.simulation_service import simulation_manager
            v = simulation_manager.get_vehicle(default_vehicle_id)
            if v is not None:
                capability_profile = CapabilityProfile.from_dict(
                    getattr(v, "capabilities", None) or {}
                )
        except Exception:
            capability_profile = None

        pcs_result = self.pcs.validate_plan(
            plan, constraints, telemetry, capability_profile=capability_profile
        )

        if decision_id:
            try:
                decision_audit_service.append_node(
                    db=db, decision_id=decision_id, node_type=NODE_PCS,
                    summary=("PCS validated" if pcs_result["valid"] else "PCS rejected"),
                    payload=pcs_result,
                )
            except Exception:
                logger.exception("Failed to append pcs node")

        if not pcs_result["valid"]:
            AuditLogger.log("REACTIVE_PROPOSAL_PCS_REJECTED", {
                "event_id": event.id,
                "violations": pcs_result["violations"],
            })
            if decision_id:
                try:
                    decision_audit_service.close_chain(
                        db=db, decision_id=decision_id,
                        summary="PCS rejected the plan",
                        payload={"violations": pcs_result["violations"]},
                    )
                except Exception:
                    logger.exception("Failed to close chain on PCS rejection")
            return {
                "event_id": event.id,
                "assessment": assessment,
                "proposal": proposal,
                "mission": None,
                "requires_operator_attention": True,
                "reasons": proposal["reasons"] + assessment["reasons"] + pcs_result["violations"],
                "pcs_result": pcs_result,
            }

        # Create the mission. System-initiated proposals (the perception
        # watcher) must still belong to a tenant, or no human can load or
        # approve them — _mission_for_user filters by tenant.
        created_by = initiator
        tenant_id = current_user.tenant_id if current_user else None
        if current_user is not None:
            requester_id = current_user.id
        else:
            # The approval queue inner-joins the requester to a real user
            # and filters by tenant, so a bare string would make the
            # request invisible. Attribute it to the service principal.
            from backend.services.principal_service import ensure_system_principal
            requester_id = ensure_system_principal(db).id
        if tenant_id is None:
            try:
                from backend.services.tenant_service import tenant_service
                default_tenant = tenant_service.ensure_default(db)
                tenant_id = default_tenant.id if default_tenant else None
            except Exception:
                logger.exception("Could not resolve default tenant for reactive mission")

        # Standing authority is advisory unless explicitly enabled: a
        # policy saying "tier 2 is pre-authorized" does not, on its own,
        # let the platform fly without a human.
        auto_approve = bool(
            settings.AUTO_APPROVE_WITHIN_STANDING_AUTHORITY
            and proposal.get("standing_authorized")
        )
        approval_requirement = "standing_authority" if auto_approve else "human"

        mission_id = str(uuid.uuid4())
        mission = Mission(
            id=mission_id,
            name=f"Response: {event.object_class} @ {event.sensor_id}",
            mission_type=MissionType.RESPONSE,
            objective=(
                f"{planned_action.title()} response to {event.object_class} "
                f"detection from {event.sensor_id}"
            ),
            state=MissionState.APPROVED if auto_approve else MissionState.AWAITING_APPROVAL,
            approved_by="standing_authority" if auto_approve else None,
            plan=plan,
            constraints=constraints,
            assigned_vehicles=[default_vehicle_id],
            created_by=created_by,
            tenant_id=tenant_id,
        )
        db.add(mission)
        db.commit()
        db.refresh(mission)

        # Link the event to the mission
        perception_service.link_to_mission(db, event.id, mission.id)

        risk_level = "high" if int(proposal["tier"]) >= 4 else "medium"
        approval_request_id = None
        if auto_approve:
            db.add(MissionEvent(
                mission_id=mission.id,
                event_type="auto_approved_standing_authority",
                actor="standing_authority",
                details={
                    "policy_name": proposal["policy_name"],
                    "tier": int(proposal["tier"]),
                    "tier_name": proposal["tier_name"],
                    "authority": proposal["authority"],
                    "planned_action": planned_action,
                },
            ))
            db.commit()
            AuditLogger.log("REACTIVE_AUTO_APPROVED", {
                "event_id": event.id,
                "mission_id": mission.id,
                "policy_name": proposal["policy_name"],
                "tier": int(proposal["tier"]),
                "planned_action": planned_action,
            })
            if decision_id:
                try:
                    decision_audit_service.append_node(
                        db=db, decision_id=decision_id, node_type=NODE_APPROVAL,
                        summary=(
                            f"Auto-approved under standing authority "
                            f"(tier {proposal['tier']})"
                        ),
                        payload={
                            "approval": "standing_authority",
                            "authority": proposal["authority"],
                            "tier": int(proposal["tier"]),
                            "planned_action": planned_action,
                        },
                        actor="standing_authority",
                    )
                except Exception:
                    logger.exception("Failed to append auto-approval node")
        else:
            # Reactive missions go through the same approval workflow as
            # operator-created ones: a request row, role metadata and an
            # event, so they appear in /approval/pending.
            tier = int(proposal["tier"])
            if tier >= 6:
                required_signatures = max(1, int(settings.TIER6_REQUIRED_SIGNATURES))
                required_roles = ["commander"]
            elif tier == 5:
                required_signatures, required_roles = 1, ["commander"]
            elif tier == 4:
                required_signatures, required_roles = 1, ["approver"]
            else:
                required_signatures, required_roles = 1, ["admin", "approver"]

            approval_request_id = str(uuid.uuid4())
            approval = ApprovalRequest(
                request_id=approval_request_id,
                requester_id=requester_id,
                action_type="mission_launch",
                action_details={
                    "mission_id": mission.id,
                    "mission_name": mission.name,
                    "risk_level": risk_level,
                    "reasons": proposal["reasons"] + assessment["reasons"],
                    "approver_roles": required_roles,
                    "source": "reactive",
                    "tier": tier,
                    "tier_name": proposal["tier_name"],
                    "authority": proposal["authority"],
                    "requested_action": requested_action,
                    "planned_action": planned_action,
                    "action_note": action_note,
                },
                status=ApprovalStatus.PENDING,
                required_signatures=required_signatures,
                required_roles=required_roles,
            )
            db.add(approval)
            db.commit()

            db.add(MissionEvent(
                mission_id=mission.id,
                event_type="approval_requested",
                actor="system",
                details={
                    "approval_request_id": approval_request_id,
                    "risk_level": risk_level,
                    "reasons": proposal["reasons"] + assessment["reasons"],
                    "source": "reactive",
                    "requested_action": requested_action,
                    "planned_action": planned_action,
                },
            ))
            db.commit()

        # Update the decision chain with the mission_id
        if decision_id:
            try:
                for node in decision_audit_service.get_chain(db, decision_id):
                    if node.mission_id is None:
                        node.mission_id = mission.id
                db.commit()
            except Exception:
                logger.exception("Failed to link chain to mission")

        # Emit mission events for the timeline
        db.add(MissionEvent(
            mission_id=mission.id,
            event_type="reactive_proposal",
            actor="system",
            details={
                "perception_event_id": event.id,
                "threat_level": assessment["threat_level"],
                "threat_score": assessment["threat_score"],
                "tier": proposal["tier"],
                "tier_name": proposal["tier_name"],
                "authority": proposal["authority"],
                "standing_authorized": proposal["standing_authorized"],
            },
        ))
        db.add(MissionEvent(
            mission_id=mission.id,
            event_type="plan_validated",
            actor="system",
            details=pcs_result,
        ))
        db.commit()

        AuditLogger.log("REACTIVE_MISSION_PROPOSED", {
            "event_id": event.id,
            "mission_id": mission.id,
            "tier": proposal["tier"],
            "tier_name": proposal["tier_name"],
        })

        return {
            "event_id": event.id,
            "assessment": assessment,
            "proposal": proposal,
            "mission": {
                "id": mission.id,
                "name": mission.name,
                "state": mission.state.value,
                "mission_type": mission.mission_type.value,
                "assigned_vehicles": mission.assigned_vehicles,
                "task_count": len(plan),
                "tenant_id": mission.tenant_id,
                "approval_request_id": approval_request_id,
                "approval_requirement": approval_requirement,
                "required_signatures": (
                    0 if auto_approve else (
                        max(1, int(settings.TIER6_REQUIRED_SIGNATURES))
                        if int(proposal["tier"]) >= 6 else 1
                    )
                ),
                "required_roles": ([] if auto_approve else (["commander"] if int(proposal["tier"]) >= 5 else (["approver"] if int(proposal["tier"]) == 4 else ["admin", "approver"]))),
                "requested_action": requested_action,
                "planned_action": planned_action,
                "action_note": action_note,
                "target": target,
                "target_source": target_source,
            },
            "requires_operator_attention": True,
            "reasons": proposal["reasons"] + assessment["reasons"],
            "pcs_result": pcs_result,
        }

    # ------------------------------------------------------------------
    _PLANNED_ACTION_BY_TIER = {
        0: "observe", 1: "observe", 2: "follow", 3: "observe",
        4: "observe", 5: "observe", 6: "observe", 7: "observe",
    }

    def _planned_action(self, proposal) -> tuple:
        """Map the ROE's requested action to what the plan will actually fly.

        The response template is observe/follow only: it never releases an
        effector. Saying so explicitly keeps an approver from believing a
        non-kinetic intercept is queued when the aircraft will simply hold
        a standoff orbit.
        """
        tier = int(proposal["tier"])
        planned = self._PLANNED_ACTION_BY_TIER.get(tier, "observe")
        requested = proposal["action"]
        if planned == requested:
            return planned, ""
        return planned, (
            f"ROE proposes '{requested}' (tier {tier}); the response "
            f"template plans '{planned}' and releases no effector"
        )

    # ------------------------------------------------------------------
    def _resolve_target(self, event) -> tuple:
        """Resolve the response target from the event's position fix.

        Prefer the sensor's local NED frame. Fall back to converting
        WGS-84 through the configured simulation origin. Never default to
        (0, 0): that silently sends the aircraft to the map origin.
        """
        if event.local_x is not None and event.local_y is not None:
            return (
                {
                    "x": float(event.local_x),
                    "y": float(event.local_y),
                    "z": float(event.local_z or 0.0),
                },
                "local_ned",
            )
        if event.lat is not None and event.lng is not None:
            loc = geo_service.global_to_local(
                float(event.lat), float(event.lng), float(event.alt_msl or 0.0)
            )
            return (
                {"x": loc["x"], "y": loc["y"], "z": loc["z"]},
                "wgs84_to_local",
            )
        raise ReactiveMissionProposerError(
            f"Event {event.id} has no position fix (local NED or WGS-84); "
            "refusing to plan a response at a guessed location."
        )

    # ------------------------------------------------------------------
    def _vehicle_telemetry(self, vehicle_id: str) -> Dict[str, Any]:
        """Fetch telemetry via the simulation manager. Safe if missing."""
        try:
            from backend.services.simulation_service import simulation_manager
            v = simulation_manager.get_vehicle(vehicle_id)
            if v:
                return v.telemetry()
        except Exception:
            logger.exception("Telemetry fetch failed for %s", vehicle_id)
        return {
            "battery": 100.0,
            "home": [0, 0, 0],
            "position": {"x": 0, "y": 0, "z": 0},
            "gps_ok": True,
            "motor_ok": True,
        }


reactive_mission_proposer = ReactiveMissionProposer()

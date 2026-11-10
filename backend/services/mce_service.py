"""
Mission Control Engine — background executor.

Drives one or more simulation vehicles through a mission task graph.
Runs in-process with FastAPI.
"""

import uuid
import time

import asyncio
import logging
import httpx
from datetime import datetime
from typing import Optional, Dict, Any, List

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import (
    MissionV2 as Mission, MissionTaskV2 as MissionTask,
    MissionEventV2 as MissionEvent, MissionState, TaskState,
)
from src.mce.pcs.mission_pcs import MissionPCS
from backend.services.failsafe_service import failsafe_service
from backend.services.decision_audit_service import (
    decision_audit_service,
    NODE_EXECUTION,
    NODE_OUTCOME,
)
from backend.services.allocation_service import allocation_service
from src.mce.llm.advisor import MissionAdvisor
from src.governance.audit_logger import AuditLogger
from src.fleet import (
    DeconflictionEngine,
    SwarmPolicyEngine,
    fleet_registry,
    fleet_event_buffer,
)
from src.c2 import C2Event, c2_dispatcher
from src.util.time import utcnow


logger = logging.getLogger("mce.service")



class MCEService:
    """Background mission executor."""

    def __init__(self, api_base: Optional[str] = None):
        from backend.config import settings
        self.api_base = api_base or settings.MCE_API_BASE
        self.pcs = MissionPCS()
        self.advisor = MissionAdvisor()
        self.deconfliction = DeconflictionEngine(
            min_separation_m=10.0,
            critical_separation_m=5.0,
            effector_envelope_m=50.0,
        )
        self.swarm_policy = SwarmPolicyEngine()

        # Phase 8.4 — reallocation requests.
        self._reallocation_requests: Dict[str, Dict[str, Any]] = {}

        # Phase 10.2 — last successful telemetry timestamp per vehicle,
        # per mission. Updated on every telemetry poll, used by the
        # comms-loss policy.
        self._last_comms: Dict[str, Dict[str, float]] = {}
        # (mission, vehicle, action) already logged, so a persistent
        # outage does not emit an event every poll.
        self._comms_lost_logged: set = set()
        self._running_missions: Dict[str, asyncio.Task] = {}
        self._paused: Dict[str, bool] = {}
        self._aborted: Dict[str, bool] = {}
        # Timestamp of the last position sample per mission (for debrief track)
        self._last_sample: Dict[str, float] = {}
        # Vehicle -> mission lease. Prevents two missions flying the same
        # airframe at the same time (which previously produced 120s
        # takeoff timeouts on the second mission).
        self._vehicle_locks: Dict[str, str] = {}
        self._mission_vehicles: Dict[str, List[str]] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def lock_conflicts(self, vehicle_ids: List[str]) -> Dict[str, str]:
        """Return {vehicle_id: mission_id} for vehicles already committed."""
        return {
            vid: self._vehicle_locks[vid]
            for vid in vehicle_ids
            if vid in self._vehicle_locks
        }

    def release_mission_locks(self, mission_id: str) -> None:
        for vid in self._mission_vehicles.pop(mission_id, []):
            if self._vehicle_locks.get(vid) == mission_id:
                self._vehicle_locks.pop(vid, None)

    def start_mission(self, mission_id: str, token: str) -> bool:
        if mission_id in self._running_missions:
            return False

        # The MCE signs its own token. Make sure the principal behind it
        # exists (fresh installs and in-process test clients have no
        # bootstrap lifespan), otherwise every command returns 401.
        from backend.services.principal_service import ensure_system_principal
        db = SessionLocal()
        try:
            ensure_system_principal(db)
            mission = db.query(Mission).filter(Mission.id == mission_id).first()
            vehicle_ids = list(mission.assigned_vehicles or []) if mission else []
        finally:
            db.close()

        conflicts = self.lock_conflicts(vehicle_ids)
        if conflicts:
            return False
        for vid in vehicle_ids:
            self._vehicle_locks[vid] = mission_id
        self._mission_vehicles[mission_id] = vehicle_ids

        # Generate a system token for internal simulator calls
        from backend.routes.auth import create_access_token
        from datetime import timedelta
        system_token = create_access_token(
            data={"sub": "system_mce", "role": "admin"},
            expires_delta=timedelta(hours=1)
        )
        task = asyncio.create_task(self._run_mission(mission_id, system_token))
        self._running_missions[mission_id] = task
        return True

    def pause_mission(self, mission_id: str):
        self._paused[mission_id] = True

    def resume_mission(self, mission_id: str):
        self._paused[mission_id] = False

    def abort_mission(self, mission_id: str):
        self._aborted[mission_id] = True

    def is_running(self, mission_id: str) -> bool:
        return mission_id in self._running_missions

    # ------------------------------------------------------------------
    # Split plan across vehicles (round-robin by task index)
    # ------------------------------------------------------------------
    def _split_plan(self, plan: List[Dict[str, Any]], vehicle_ids: List[str],
                    mission_type: str = "custom",
                    constraints: Dict[str, Any] = None) -> Dict[str, List[Dict[str, Any]]]:
        """
        Allocate tasks across the fleet using the AllocationService.

        Grid missions (survey, grid_scan, search) take a different path:
        tasks are bundled by (x, y) so each grid point's task set stays
        on one vehicle. This prevents two vehicles from being assigned
        tasks at the same (x, y) during overlapping time windows, which
        the deconfliction engine would (correctly) reject as a collision.

        Each vehicle's bucket gets a synthetic takeoff prepended and a
        synthetic land appended, each with a per-vehicle-unique
        order_index. Non-unique values would cause _ensure_task_row to
        reuse a COMPLETED row from another vehicle and silently skip this
        vehicle's takeoff/land.
        """
        if len(vehicle_ids) == 1:
            return {vehicle_ids[0]: sorted(plan, key=lambda t: t.get("order_index", 0))}

        from backend.services.simulation_service import simulation_manager

        # Build vehicle snapshots for the allocator
        vehicle_snapshots = []
        for vid in vehicle_ids:
            v = simulation_manager.get_vehicle(vid)
            if not v:
                continue
            vehicle_snapshots.append({
                "id": vid,
                "status": v.status,
                "battery": v.battery,
                "position": {
                    "x": v.position[0], "y": v.position[1], "z": v.position[2],
                },
                "capabilities": getattr(v, "capabilities", None) or {},
            })

        if not vehicle_snapshots:
            # Fallback to round-robin if no vehicle is available
            buckets = {vid: [] for vid in vehicle_ids}
            for i, task in enumerate(sorted(plan, key=lambda t: t.get("order_index", 0))):
                buckets[vehicle_ids[i % len(vehicle_ids)]].append(task)
            return buckets

        # Separate takeoff/land tasks — we manage those per vehicle
        middle_tasks = [
            t for t in plan if t.get("task_type") not in ("takeoff", "land")
        ]
        first_takeoff = next((t for t in plan if t.get("task_type") == "takeoff"), None)
        cruise_alt = 20.0
        if first_takeoff:
            cruise_alt = float(first_takeoff.get("parameters", {}).get("altitude", 20.0))

        # Grid missions: contiguous spatial split (no per-task allocator)
        if mission_type in ("survey", "grid_scan", "search", "patrol", "waypoint_list"):
            buckets = self._split_grid_contiguous(
                middle_tasks, vehicle_snapshots, cruise_alt,
            )
            for vid in vehicle_ids:
                if vid not in buckets:
                    buckets[vid] = []
            return buckets

        result = allocation_service.allocate(
            plan=middle_tasks,
            vehicles=vehicle_snapshots,
            mission_type=mission_type,
            constraints=constraints or {},
        )

        buckets: Dict[str, List[Dict[str, Any]]] = {}
        for vid_idx, vid in enumerate(vehicle_ids):
            assigned = result["assignments"].get(vid, [])
            if not assigned:
                buckets[vid] = []
                continue
            # Prepend takeoff, append land. Unique order_index per
            # vehicle so _ensure_task_row does not confuse vehicles.
            takeoff_task = {
                "id": f"auto-takeoff-{vid}",
                "order_index": -(vid_idx + 1),
                "task_type": "takeoff",
                "parameters": {"altitude": cruise_alt},
                "depends_on": [],
            }
            land_task = {
                "id": f"auto-land-{vid}",
                "order_index": 10000 + vid_idx,
                "task_type": "land",
                "parameters": {},
                "depends_on": [],
            }
            buckets[vid] = [takeoff_task] + sorted(assigned, key=lambda t: t.get("order_index", 0)) + [land_task]

        return buckets

    def _bundle_tasks_by_xy(self, tasks: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
        """Group tasks by (x, y), preserving plan order.

        Tasks without x/y in their parameters (e.g. hover) attach to the
        bundle in progress — they occur at the same physical position as
        the task before them.
        """
        bundles: List[List[Dict[str, Any]]] = []
        current: List[Dict[str, Any]] = []
        current_xy = None
        for task in tasks:
            params = task.get("parameters", {}) or {}
            x = params.get("x")
            y = params.get("y")
            xy = (x, y) if x is not None and y is not None else None

            if xy is None:
                if current:
                    current.append(task)
                else:
                    bundles.append([task])
                continue

            if current_xy is None or xy == current_xy:
                current.append(task)
                current_xy = xy
            else:
                if current:
                    bundles.append(current)
                current = [task]
                current_xy = xy

        if current:
            bundles.append(current)
        return bundles

    def _split_grid_contiguous(self, middle_tasks: List[Dict[str, Any]],
                               vehicle_snapshots: List[Dict[str, Any]],
                               cruise_alt: float) -> Dict[str, List[Dict[str, Any]]]:
        """Split grid mission tasks into N contiguous spatial groups.

        Bundles tasks by (x, y), then distributes bundles sequentially
        across vehicles so each vehicle flies a contiguous block of the
        grid. Each grid point's tasks stay on one vehicle.

        The RTL navigate (last item, targeting (0, 0)) is attached only
        to the last non-empty vehicle to avoid a home-approach conflict.
        """
        if not middle_tasks:
            return {s["id"]: [] for s in vehicle_snapshots}

        # Detect and strip the RTL navigate (last item, target = 0,0)
        rtl_task: Optional[Dict[str, Any]] = None
        grid_tasks = list(middle_tasks)
        if grid_tasks:
            last = grid_tasks[-1]
            lp = last.get("parameters", {}) or {}
            if (last.get("task_type") == "navigate"
                    and lp.get("x") == 0 and lp.get("y") == 0):
                rtl_task = grid_tasks.pop()

        bundles = self._bundle_tasks_by_xy(grid_tasks)
        if not bundles:
            return {s["id"]: [] for s in vehicle_snapshots}

        # Dedupe by (x, y). Patrol with loops>1 produces the same
        # waypoint twice; waypoint_list can too if the operator lists a
        # point twice. Distributing duplicates across vehicles would put
        # two vehicles at the same (x,y) at overlapping times, which the
        # deconfliction engine correctly flags. Collapsing to one bundle
        # per distinct position makes multi-vehicle execution safe.
        # Seed dedupe with the home position if RTL is present, so any
        # waypoint at (0,0) is dropped — RTL already returns there, and
        # duplicating it across vehicles produces a real conflict.
        seen_positions = set()
        if rtl_task is not None:
            seen_positions.add((0, 0))
        deduped_bundles = []
        duplicates_dropped = 0
        for bundle in bundles:
            p0 = bundle[0].get("parameters", {}) or {}
            pos = (p0.get("x"), p0.get("y"))
            if pos in seen_positions:
                duplicates_dropped += 1
                continue
            seen_positions.add(pos)
            deduped_bundles.append(bundle)

        if duplicates_dropped:
            print(
                f"[MCE] grid split: dropped {duplicates_dropped} duplicate "
                f"position bundle(s) (loops>1 in multi-vehicle mode; each "
                f"waypoint flown once)",
                flush=True,
            )

        bundles = deduped_bundles

        n = len(vehicle_snapshots)
        buckets: Dict[str, List[Dict[str, Any]]] = {s["id"]: [] for s in vehicle_snapshots}
        for i, bundle in enumerate(bundles):
            vid_idx = (i * n) // len(bundles)
            if vid_idx >= n:
                vid_idx = n - 1
            buckets[vehicle_snapshots[vid_idx]["id"]].extend(bundle)

        non_empty = [s["id"] for s in vehicle_snapshots if buckets[s["id"]]]
        last_vid = non_empty[-1] if non_empty else None

        result: Dict[str, List[Dict[str, Any]]] = {}
        for vid_idx, s in enumerate(vehicle_snapshots):
            vid = s["id"]
            assigned = buckets.get(vid, [])
            if not assigned:
                result[vid] = []
                continue
            takeoff = {
                "id": f"auto-takeoff-{vid}",
                "order_index": -(vid_idx + 1),
                "task_type": "takeoff",
                "parameters": {"altitude": cruise_alt},
                "depends_on": [],
            }
            land = {
                "id": f"auto-land-{vid}",
                "order_index": 10000 + vid_idx,
                "task_type": "land",
                "parameters": {},
                "depends_on": [],
            }
            plan = [takeoff] + assigned
            if vid == last_vid and rtl_task is not None:
                plan.append(rtl_task)
            plan.append(land)
            result[vid] = plan

        return result


    # ------------------------------------------------------------------
    # Main mission loop
    # ------------------------------------------------------------------
    async def _run_mission(self, mission_id: str, token: str):
        db: Session = SessionLocal()
        try:
            mission = db.query(Mission).filter(Mission.id == mission_id).first()
            if not mission:
                logger.error("Mission %s not found", mission_id)
                return

            vehicle_ids = mission.assigned_vehicles or []
            if not vehicle_ids:
                self._fail_mission(db, mission, "No vehicles assigned")
                return

            self._log_event(db, mission_id, "mission_start", "system", {
                "vehicle_ids": vehicle_ids,
                "multi_vehicle": len(vehicle_ids) > 1,
            })

            # Append an execution node to the mission's decision chain
            try:
                chains = decision_audit_service.list_chains(
                    db=db, mission_id=mission_id, limit=5,
                )
                for chain in chains["items"]:
                    if not decision_audit_service.is_closed(db, chain["decision_id"]):
                        decision_audit_service.append_node(
                            db=db,
                            decision_id=chain["decision_id"],
                            node_type=NODE_EXECUTION,
                            summary=f"MCE dispatched to {vehicle_ids}",
                            payload={"vehicle_ids": vehicle_ids},
                        )
            except Exception:
                logger.exception("Failed to append execution node")

            # Pre-flight health check
            from backend.services.simulation_service import simulation_manager
            for vid in vehicle_ids:
                v = simulation_manager.get_vehicle(vid)
                if not v:
                    self._fail_mission(db, mission, f"Vehicle {vid} not found in simulator.")
                    return
                if v.status == "failed":
                    self._fail_mission(db, mission, f"Vehicle {vid} is in a FAILED state. Please reset it in the Vehicles page.")
                    return

            mission.state = MissionState.EXECUTING
            mission.started_at = utcnow()
            db.commit()

            plan = mission.plan or []
            constraints = mission.constraints or {}
            mission_type = mission.mission_type.value if mission.mission_type else "custom"
            buckets = self._split_plan(plan, vehicle_ids, mission_type=mission_type, constraints=constraints)

            # Log the allocation decision
            self._log_event(db, mission_id, "fleet_allocated", "system", {
                "vehicles": vehicle_ids,
                "task_counts": {vid: len(tasks) for vid, tasks in buckets.items()},
            })

            # Phase 8 — deconfliction check
            # Run before execution. If critical conflicts exist, abort
            # the mission cleanly. Warnings are logged but do not block.
            conflicts = self.deconfliction.check_plans(buckets)
            summary = self.deconfliction.summarise(conflicts)

            if summary["count"] > 0:
                self._log_event(
                    db, mission_id, "fleet_deconfliction", "system", summary,
                )

            if summary["critical"] > 0:
                self._fail_mission(
                    db, mission,
                    f"Fleet deconfliction: {summary['critical']} critical "
                    f"conflict(s) detected before execution",
                )
                return

            # Launch one coroutine per vehicle, in parallel
            results = await asyncio.gather(
                *[
                    self._run_vehicle_plan(db, mission, vid, buckets[vid], constraints, token)
                    for vid in vehicle_ids
                ],
                return_exceptions=True,
            )

            # Evaluate first-round results
            failed_vehicles = []
            exact_error = None
            for vid, result in zip(vehicle_ids, results):
                if isinstance(result, Exception):
                    exact_error = str(result)
                    self._log_event(db, mission_id, "vehicle_error", "system", {
                        "vehicle_id": vid, "error": exact_error
                    })
                    failed_vehicles.append(vid)
                elif result is False:
                    failed_vehicles.append(vid)

            # Only attempt reassignment when another assigned vehicle could
            # take over. A single-vehicle mission has no reassignment path,
            # so reporting it as "unavailable" adds noise without recovery.
            has_alternate_vehicle = any(
                vehicle_id not in failed_vehicles for vehicle_id in vehicle_ids
            )
            if failed_vehicles and not self._aborted.get(mission_id):
                if has_alternate_vehicle:
                    reassigned = await self._reassign_pending(
                        db, mission, failed_vehicles, constraints, token
                    )
                    if not reassigned:
                        self._fail_mission(
                            db, mission,
                            "Sub-plan failed and no alternate vehicle could take over."
                        )
                        return
                else:
                    self._fail_mission(
                        db, mission, f"Sub-plan failed: {exact_error or 'Unknown error'}"
                    )
                    return

            # Check for any task still pending after both rounds
            pending_count = db.query(MissionTask).filter(
                MissionTask.mission_id == mission.id,
                MissionTask.state.in_([TaskState.PENDING, TaskState.RUNNING]),
            ).count()
            any_failure = pending_count > 0

            if self._aborted.get(mission_id):
                mission.state = MissionState.ABORTED
                mission.completed_at = utcnow()
                mission.error_message = "Aborted by operator"
                db.commit()
                self._log_event(db, mission_id, "mission_aborted", "system", {})
                # Close any open decision chains with the abort outcome
                self._close_decision_chains(
                    db=db,
                    mission_id=mission_id,
                    summary="Mission aborted by operator",
                    payload={"final_state": "aborted", "aborted_by": "operator"},
                )
                # Send abort to all vehicles
                for vid in vehicle_ids:
                    await self._send_vehicle_command(vid, "abort", {}, token)
                return

            if any_failure:
                self._fail_mission(db, mission, "One or more vehicle sub-plans failed")
                return

            # Sanity: a mission with zero executed tasks is a bug, not a
            # success. Fail loudly so the operator sees it in the UI
            # instead of a silent "completed" with no motion.
            executed_count = db.query(MissionEvent).filter(
                MissionEvent.mission_id == mission.id,
                MissionEvent.event_type == "task_start",
            ).count()
            if executed_count == 0:
                self._fail_mission(
                    db, mission,
                    "Mission completed but executed zero tasks. This usually "
                    "means the plan was empty after allocation — check that the "
                    "mission has valid parameters (waypoints for patrol, polygon "
                    "for perimeter, grid params for grid_scan/survey/search). "
                    "If you relied on the LLM to infer parameters, enable the "
                    "LLM advisor or provide parameters manually."
                )
                return
            mission.state = MissionState.COMPLETED
            mission.completed_at = utcnow()
            db.commit()
            self._log_event(db, mission_id, "mission_completed", "system", {})
            AuditLogger.log("MISSION_COMPLETED", {"mission_id": mission_id})

            self._close_decision_chains(
                db=db,
                mission_id=mission_id,
                summary="Mission completed",
                payload={"mission_id": mission_id, "final_state": "completed"},
            )

        except Exception as e:
            logger.exception("MCE error on mission %s", mission_id)
            try:
                mission = db.query(Mission).filter(Mission.id == mission_id).first()
                if mission:
                    self._fail_mission(db, mission, str(e))
            except Exception:
                pass
        finally:
            db.close()
            self._running_missions.pop(mission_id, None)
            self._paused.pop(mission_id, None)
            self._aborted.pop(mission_id, None)
            self._last_sample.pop(mission_id, None)
            for key in [k for k in self._comms_lost_logged if k[0] == mission_id]:
                self._comms_lost_logged.discard(key)
            self.release_mission_locks(mission_id)

    # ------------------------------------------------------------------
    # Per-vehicle sub-plan executor
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Fail-safe evaluation
    # ------------------------------------------------------------------
    async def _reassign_pending(
        self,
        db: Session,
        mission: Mission,
        failed_vehicles: List[str],
        constraints: Dict[str, Any],
        token: str,
    ) -> bool:
        """Retry unfinished mission tasks on an assigned healthy vehicle.

        Task-to-vehicle assignments are held in memory during the first
        execution round, so recovery rebuilds the unfinished task list from
        the mission plan and persisted task states. Completed tasks are never
        replayed.
        """
        from backend.services.simulation_service import simulation_manager

        failed = set(failed_vehicles)
        persisted = {
            task.order_index: task
            for task in db.query(MissionTask)
            .filter(MissionTask.mission_id == mission.id)
            .all()
        }
        unfinished = []
        for task_def in sorted(mission.plan or [], key=lambda task: task.get("order_index", 0)):
            task_row = persisted.get(task_def.get("order_index"))
            if task_row is None or task_row.state in (
                TaskState.PENDING, TaskState.READY, TaskState.RUNNING, TaskState.FAILED,
            ):
                unfinished.append(task_def)

        if not unfinished:
            return True

        candidates = []
        unavailable = []
        for vehicle_id in mission.assigned_vehicles or []:
            if vehicle_id in failed:
                unavailable.append({"vehicle_id": vehicle_id, "reason": "sub-plan failed"})
                continue
            vehicle = simulation_manager.get_vehicle(vehicle_id)
            if not vehicle:
                unavailable.append({"vehicle_id": vehicle_id, "reason": "vehicle unavailable"})
                continue
            if vehicle.status == "failed":
                unavailable.append({"vehicle_id": vehicle_id, "reason": "vehicle status is failed"})
                continue
            if vehicle.battery < 15.0:
                unavailable.append({"vehicle_id": vehicle_id, "reason": "battery below 15% reserve"})
                continue
            candidates.append(vehicle_id)

        if not candidates:
            self._log_event(db, mission.id, "task_reassignment_unavailable", "system", {
                "failed_vehicles": sorted(failed),
                "assigned_vehicles": mission.assigned_vehicles or [],
                "unavailable_vehicles": unavailable,
                "unfinished_task_order_indices": [
                    task.get("order_index") for task in unfinished
                ],
                "reason": "No healthy assigned vehicle is available for unfinished tasks",
            })
            return False

        for vehicle_id in candidates:
            self._log_event(db, mission.id, "tasks_reassigned", "system", {
                "failed_vehicles": sorted(failed),
                "vehicle_id": vehicle_id,
                "task_order_indices": [task.get("order_index") for task in unfinished],
            })
            try:
                if await self._run_vehicle_plan(
                    db, mission, vehicle_id, unfinished, constraints, token,
                ):
                    return True
            except Exception:
                logger.exception(
                    "Failed to reassign mission %s tasks to vehicle %s",
                    mission.id, vehicle_id,
                )
        return False

    async def _check_failsafe(
        self,
        db: Session,
        mission: "Mission",
        vehicle_id: str,
        telemetry: Dict[str, Any],
        token: str,
    ) -> bool:
        """
        Evaluate fail-safe thresholds against live telemetry.

        Returns True if a fail-safe action was triggered (mission should stop),
        False if the mission should continue.

        Side effects:
          - Logs a 'failsafe_triggered' event
          - Transitions the mission to FAILED (or COMPLETED for successful RTL)
          - Sends the appropriate command to the vehicle
        """
        constraints = mission.constraints or {}
        decision = failsafe_service.evaluate(
            telemetry=telemetry,
            constraints=constraints,
            mission_state=mission.state.value if mission.state else "executing",
        )

        if decision["action"] == "none":
            return False

        # Emit a dedicated event so the audit trail shows the fail-safe
        self._log_event(db, mission.id, "failsafe_triggered", "system", {
            "vehicle_id": vehicle_id,
            "action": decision["action"],
            "reason": decision["reason"],
            "severity": decision["severity"],
            "triggered_by": decision.get("triggered_by"),
            "telemetry_snapshot": {
                "battery": telemetry.get("battery"),
                "position": telemetry.get("position"),
                "status": telemetry.get("status"),
                "motor_ok": telemetry.get("motor_ok"),
            },
        })

        AuditLogger.log("FAILSAFE_TRIGGERED", {
            "mission_id": mission.id,
            "vehicle_id": vehicle_id,
            "action": decision["action"],
            "reason": decision["reason"],
        })

        # Send the corresponding vehicle command
        if decision["action"] == "rtl":
            await self._send_vehicle_command(vehicle_id, "rtl", {}, token)
        elif decision["action"] == "land":
            await self._send_vehicle_command(vehicle_id, "land", {}, token)
        elif decision["action"] == "abort":
            await self._send_vehicle_command(vehicle_id, "abort", {}, token)

        # Transition the mission. Use FAILED so it clearly ended in a
        # non-operational state, with the reason captured.
        from backend.models import MissionState
        mission.state = MissionState.FAILED
        mission.error_message = f"Fail-safe: {decision['reason']}"
        mission.completed_at = utcnow()
        db.commit()

        # Mark this mission as aborted in-memory so all running loops exit
        self._aborted[mission.id] = True

        logger.warning(
            "FAILSAFE on mission %s: %s (%s)",
            mission.id, decision["action"], decision["reason"],
        )
        return True

    async def _run_vehicle_plan(
        self,
        db: Session,
        mission: Mission,
        vehicle_id: str,
        tasks: List[Dict[str, Any]],
        constraints: Dict[str, Any],
        token: str,
    ) -> bool:
        if not tasks:
            return True

        for task_def in tasks:
            if self._aborted.get(mission.id):
                return False

            while self._paused.get(mission.id):
                if self._aborted.get(mission.id):
                    return False
                await asyncio.sleep(1)

            self._touch_heartbeat(db, mission.id)

            task_row = self._ensure_task_row(db, mission.id, task_def)
            if task_row.state == TaskState.COMPLETED:
                continue

            task_row.state = TaskState.RUNNING
            task_row.started_at = utcnow()
            db.commit()
            self._log_event(db, mission.id, "task_start", "system", {
                "task_id": task_row.id,
                "task_type": task_row.task_type,
                "order_index": task_row.order_index,
                "vehicle_id": vehicle_id,
                "parameters": task_row.parameters,
            })

            success = await self._execute_task(
                db, mission, task_row, vehicle_id, constraints, token
            )

            if not success:
                task_row.state = TaskState.FAILED
                task_row.completed_at = utcnow()
                db.commit()
                return False

            task_row.state = TaskState.COMPLETED
            task_row.completed_at = utcnow()
            db.commit()
            self._log_event(db, mission.id, "task_end", "system", {
                "task_type": task_row.task_type,
                "order_index": task_row.order_index,
                "vehicle_id": vehicle_id,
            })

            # Phase 8.4 — consume any pending reallocation request at
            # the task boundary and, if a healthy alternate vehicle
            # exists, hand off the remaining tasks to it.
            if mission.id in self._reallocation_requests:
                request = self._reallocation_requests.pop(mission.id)
                handoff = await self._attempt_handoff(
                    db, mission, vehicle_id, request,
                )
                if handoff:
                    # Return False so the caller stops executing this
                    # vehicle's plan; the new vehicle is now responsible
                    # for the remaining tasks.
                    self._log_event(
                        db, mission.id, "reallocation_executed", "system", handoff,
                    )
                    return False

        return True

    # ------------------------------------------------------------------
    # Single task executor
    # ------------------------------------------------------------------
    async def _execute_task(
        self,
        db: Session,
        mission: Mission,
        task_row: MissionTask,
        vehicle_id: str,
        constraints: Dict[str, Any],
        token: str,
    ) -> bool:
        ttype = task_row.task_type
        params = task_row.parameters or {}

        if ttype == "takeoff":
            cmd, cmd_params = "takeoff", {"altitude": params.get("altitude", 10.0)}
        elif ttype == "navigate":
            cmd, cmd_params = "navigate", {
                "x": params.get("x", 0),
                "y": params.get("y", 0),
                "z": params.get("z", 10),
            }
        elif ttype == "hover":
            cmd, cmd_params = "hover", {}
        elif ttype == "land":
            cmd, cmd_params = "land", {}
        else:
            logger.warning("Unknown task type: %s", ttype)
            return False

        ok = await self._send_vehicle_command(vehicle_id, cmd, cmd_params, token)
        if not ok:
            self._log_event(db, mission.id, "command_rejected", "system", {
                "vehicle_id": vehicle_id,
                "task_type": ttype,
                "parameters": cmd_params,
                "note": "Check backend terminal for the exact HTTP error (likely a token issue or the vehicle is in a FAILED state)."
            })
            return False

        return await self._wait_for_task_completion(
            db, mission, task_row, vehicle_id, constraints, token,
            command=cmd, command_params=cmd_params,
        )

    # ------------------------------------------------------------------
    # Poll telemetry until task appears complete
    # ------------------------------------------------------------------
    async def _wait_for_task_completion(
        self,
        db: Session,
        mission: Mission,
        task_row: MissionTask,
        vehicle_id: str,
        constraints: Dict[str, Any],
        token: str,
        command: Optional[str] = None,
        command_params: Optional[Dict[str, Any]] = None,
    ) -> bool:
        max_wait = 120.0
        elapsed = 0.0
        poll_interval = 1.0
        pcs_check_interval = 2.0
        last_pcs_check = 0.0

        heartbeat_interval = 30.0  # write heartbeat every 30s while waiting
        last_heartbeat = 0.0
        paused_announced = False

        while elapsed < max_wait:
            await asyncio.sleep(poll_interval)

            if self._aborted.get(mission.id):
                return False

            # Operator pause: hold position, stop the task clock, and
            # re-issue the task command when the operator resumes.
            if self._paused.get(mission.id):
                if not paused_announced:
                    try:
                        await self._send_vehicle_command(vehicle_id, "hover", {}, token)
                    except Exception:
                        logger.debug("hover-on-pause failed", exc_info=True)
                    self._touch_heartbeat(db, mission.id)
                    paused_announced = True
                continue

            if paused_announced:
                paused_announced = False
                if command:
                    try:
                        await self._send_vehicle_command(
                            vehicle_id, command, command_params or {}, token
                        )
                    except Exception:
                        logger.debug("resume re-issue failed", exc_info=True)

            elapsed += poll_interval

            if elapsed - last_heartbeat > heartbeat_interval:
                last_heartbeat = elapsed
                self._touch_heartbeat(db, mission.id)

            telemetry = await self._get_telemetry(vehicle_id, token)
            if telemetry is None:
                # Comms loss — check the fleet's policy before giving up.
                # One missed poll is not an outage: the method anchors a
                # grace clock and only acts after the policy timeout.
                await self._check_comms_loss(db, mission, vehicle_id, token)
                continue
            # Good telemetry — record the timestamp
            self._last_comms.setdefault(mission.id, {})[vehicle_id] = time.time()

            # Fail-safe check runs on every telemetry poll, BEFORE any
            # other logic. If it triggers, the mission is over.
            triggered = await self._check_failsafe(db, mission, vehicle_id, telemetry, token)
            if triggered:
                return False

            # Position sample for the debrief replay (every ~3 seconds)
            now_ts = time.time()
            if now_ts - self._last_sample.get(mission.id, 0.0) >= 3.0:
                self._last_sample[mission.id] = now_ts
                pos = telemetry.get("position", {}) or {}
                g = telemetry.get("global", {}) or {}
                self._log_event(db, mission.id, "position_sample", "system", {
                    "vehicle_id": vehicle_id,
                    "x": pos.get("x"),
                    "y": pos.get("y"),
                    "z": pos.get("z"),
                    "lat": g.get("lat"),
                    "lng": g.get("lng"),
                    "battery": telemetry.get("battery"),
                    "status": telemetry.get("status"),
                })

            if task_row.task_type == "takeoff":
                if telemetry["status"] == "hovering" and \
                   telemetry["position"]["z"] >= task_row.parameters.get("altitude", 10.0) - 1.0:
                    return True
            elif task_row.task_type == "navigate":
                tx = task_row.parameters.get("x", 0)
                ty = task_row.parameters.get("y", 0)
                tz = task_row.parameters.get("z", 0)
                pos = telemetry["position"]
                if (abs(pos["x"] - tx) < 1.0 and abs(pos["y"] - ty) < 1.0 and abs(pos["z"] - tz) < 1.0):
                    return True
                if telemetry["status"] == "hovering":
                    return True
            elif task_row.task_type == "hover":
                target_secs = task_row.parameters.get("seconds", 5)
                if elapsed >= target_secs:
                    return True
            elif task_row.task_type == "land":
                if telemetry["status"] == "landed" or telemetry["position"]["z"] < 0.5:
                    return True

            if telemetry["status"] == "failed":
                self._log_event(db, mission.id, "vehicle_failure", "system", {
                    "vehicle_id": vehicle_id,
                    "telemetry": telemetry,
                })
                return False

            if elapsed - last_pcs_check >= pcs_check_interval:
                last_pcs_check = elapsed
                remaining = [
                    {"task_type": t.task_type, "parameters": t.parameters}
                    for t in db.query(MissionTask)
                    .filter(
                        MissionTask.mission_id == mission.id,
                        MissionTask.state.in_([TaskState.PENDING, TaskState.RUNNING]),
                    ).all()
                ]
                pcs_result = self.pcs.validate_in_flight(remaining, constraints, telemetry)
                if not pcs_result["valid"]:
                    self._log_event(db, mission.id, "constraint_violation", "system",
                                    {"vehicle_id": vehicle_id, **pcs_result})
                    advice = self.advisor.suggest_mitigations(
                        pcs_result["violations"],
                        {"mission_id": mission.id, "remaining_tasks": len(remaining),
                         "vehicle_id": vehicle_id, "telemetry": telemetry},
                    )
                    self._log_event(db, mission.id, "llm_advice", "llm", advice)
                    mission.state = MissionState.PAUSED
                    db.commit()
                    self._paused[mission.id] = True
                    logger.warning("Mission %s paused due to constraint violation", mission.id)

        self._log_event(db, mission.id, "task_timeout", "system", {
            "task_order_index": task_row.order_index,
            "vehicle_id": vehicle_id,
            "elapsed": elapsed,
        })
        return False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _touch_heartbeat(self, db: Session, mission_id: str):
        """Update the mission's last_heartbeat timestamp."""
        from backend.models import MissionV2 as Mission
        try:
            m = db.query(Mission).filter(Mission.id == mission_id).first()
            if m:
                m.last_heartbeat = utcnow()
                db.commit()
        except Exception:
            logger.exception("Heartbeat update failed for %s", mission_id)

    def _ensure_task_row(self, db: Session, mission_id: str, task_def: Dict[str, Any]) -> MissionTask:
        existing = db.query(MissionTask).filter(
            MissionTask.mission_id == mission_id,
            MissionTask.order_index == task_def["order_index"],
        ).first()
        if existing:
            return existing

        # MissionTask.id is a table-wide primary key. Auto-takeoff
        # and auto-land tasks carry ids like "auto-takeoff-<vid>",
        # which collide across missions that use the same vehicle.
        # Fall back to a fresh uuid4 when the proposed id already
        # exists (in this mission or any other).
        proposed_id = task_def.get("id")
        if proposed_id is None:
            proposed_id = str(uuid.uuid4())
        else:
            _clash = db.query(MissionTask).filter(
                MissionTask.id == proposed_id,
            ).first()
            if _clash is not None:
                proposed_id = str(uuid.uuid4())

        row = MissionTask(
            id=proposed_id,
            mission_id=mission_id,
            order_index=task_def["order_index"],
            task_type=task_def["task_type"],
            parameters=task_def.get("parameters", {}),
            depends_on=task_def.get("depends_on", []),
            state=TaskState.PENDING,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    async def _send_vehicle_command(self, vehicle_id: str, command: str,
                                     parameters: Dict[str, Any], token: str) -> bool:
        url = f"{self.api_base}/sim/vehicles/{vehicle_id}/command"
        headers = {"Authorization": f"Bearer {token}"}
        body = {"command": command, "parameters": parameters}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.post(url, json=body, headers=headers)
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code} - {r.text}")
                return True
        except Exception as e:
            raise RuntimeError(f"Simulator rejected '{command}' for {vehicle_id}: {e}")

    async def _get_telemetry(self, vehicle_id: str, token: str) -> Optional[Dict[str, Any]]:
        url = f"{self.api_base}/sim/vehicles/{vehicle_id}/telemetry"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.get(url, headers=headers)
                if r.status_code == 200:
                    return r.json()
                logger.warning(
                    "Telemetry fetch for %s returned HTTP %s", vehicle_id, r.status_code
                )
        except Exception as e:
            logger.warning("Telemetry fetch failed for %s: %s", vehicle_id, e)
        return None

    # ------------------------------------------------------------------
    # Comms-loss policy
    # ------------------------------------------------------------------
    # Fallback grace window when the vehicle is not in a fleet with an
    # explicit policy. A single missed poll (or one slow request) must not
    # abort a mission.
    COMMS_GRACE_S = 15.0

    def _comms_policy_for(self, vehicle_id: str):
        """Return the fleet's comms-loss policy for a vehicle, if any."""
        try:
            for fleet in fleet_registry.all():
                if fleet.comms_loss_policy and fleet.get_member(vehicle_id):
                    return fleet.comms_loss_policy
        except Exception:
            logger.exception("Fleet policy lookup failed for %s", vehicle_id)
        return None

    async def _check_comms_loss(self, db: Session, mission, vehicle_id: str, token: str) -> None:
        """Apply the comms-loss policy. Returns None; raises on terminal action."""
        now = time.time()
        last = self._last_comms.setdefault(mission.id, {}).get(vehicle_id)
        if last is None:
            # First failed poll: start the clock instead of failing instantly.
            self._last_comms[mission.id][vehicle_id] = now
            return

        policy = self._comms_policy_for(vehicle_id)
        timeout = float(policy.timeout_s) if policy else self.COMMS_GRACE_S
        elapsed = now - last
        if elapsed < timeout:
            return

        action = policy.action if policy else "continue"
        key = (mission.id, vehicle_id, action)
        if key not in self._comms_lost_logged:
            self._comms_lost_logged.add(key)
            self._log_event(db, mission.id, "comms_lost", "system", {
                "vehicle_id": vehicle_id,
                "seconds_since_last_telemetry": round(elapsed, 1),
                "policy_action": action,
                "policy_source": "fleet" if policy else "default",
            })
            AuditLogger.log("COMMS_LOST", {
                "mission_id": mission.id,
                "vehicle_id": vehicle_id,
                "seconds": round(elapsed, 1),
                "action": action,
            })

        if action == "hold":
            try:
                await self._send_vehicle_command(vehicle_id, "hover", {}, token)
            except Exception:
                logger.warning("hover-on-comms-loss failed for %s", vehicle_id, exc_info=True)
            return
        if action in ("rtl", "land"):
            try:
                await self._send_vehicle_command(vehicle_id, action, {}, token)
            except Exception:
                logger.warning("%s-on-comms-loss failed for %s", action, vehicle_id, exc_info=True)
            raise RuntimeError(
                f"Comms lost with vehicle {vehicle_id} for {elapsed:.0f}s; "
                f"{action.upper()} commanded by fleet policy"
            )
        # action == "continue": keep waiting; the task timeout still applies.

    def _log_event(self, db: Session, mission_id: str, event_type: str,
                   actor: str, details: Dict[str, Any]):
        evt = MissionEvent(
            mission_id=mission_id,
            event_type=event_type,
            actor=actor,
            details=details,
        )
        db.add(evt)
        db.commit()

        # Phase 11.1 — mirror this event to the C2 dispatcher.
        # Fire-and-forget; failures never block the mission loop.
        try:
            c2_event = C2Event.from_mission_event(
                mission_id=mission_id,
                event_type=event_type,
                actor=actor,
                details=details,
            )
            c2_dispatcher.dispatch_async(c2_event)
        except Exception:
            logger.exception("C2 dispatch failed for %s", event_type)


    def _close_decision_chains(
        self,
        db: Session,
        mission_id: str,
        summary: str,
        payload: dict = None,
    ) -> None:
        """
        Close any open decision chains for this mission.

        Idempotent: if a chain is already closed, it is skipped. This
        means the helper can be safely called from multiple terminal
        paths without double-closing.
        """
        try:
            chains = decision_audit_service.list_chains(
                db=db, mission_id=mission_id, limit=5,
            )
            for chain in chains["items"]:
                if not decision_audit_service.is_closed(db, chain["decision_id"]):
                    decision_audit_service.close_chain(
                        db=db,
                        decision_id=chain["decision_id"],
                        summary=summary,
                        payload=payload or {"mission_id": mission_id},
                    )
        except Exception:
            logger.exception(
                "Failed to close decision chain for mission %s", mission_id
            )
    def _fail_mission(self, db: Session, mission: Mission, reason: str):
        mission.state = MissionState.FAILED
        mission.error_message = reason
        mission.completed_at = utcnow()
        db.commit()
        self._log_event(db, mission.id, "mission_failed", "system", {"reason": reason})
        AuditLogger.log("MISSION_FAILED", {"mission_id": mission.id, "reason": reason})

        self._close_decision_chains(
            db=db,
            mission_id=mission.id,
            summary=f"Mission failed: {reason}",
            payload={"reason": reason, "final_state": "failed"},
        )


    # ------------------------------------------------------------------
    # Abort + DB state transition (safe to call whether or not the
    # mission is currently running)
    # ------------------------------------------------------------------
    def abort_and_update_state(self, mission_id: str) -> dict:
        """Set the abort flag and transition the mission to ABORTED immediately."""
        self._aborted[mission_id] = True
        self._paused[mission_id] = False   # unpause so the loop can exit

        from backend.database import SessionLocal
        from backend.models import (
            MissionV2 as Mission, MissionEventV2 as MissionEvent,
            MissionState,
        )

        db = SessionLocal()
        result = {"mission_id": mission_id, "previous_state": None, "new_state": None}
        try:
            mission = db.query(Mission).filter(Mission.id == mission_id).first()
            if not mission:
                result["error"] = "Mission not found"
                return result

            result["previous_state"] = mission.state.value

            # Only transition missions that are in-flight
            terminal = (MissionState.COMPLETED, MissionState.FAILED, MissionState.ABORTED)
            if mission.state in terminal:
                result["note"] = "Mission already in terminal state"
                result["new_state"] = mission.state.value
                return result

            mission.state = MissionState.ABORTED
            mission.completed_at = utcnow()
            mission.error_message = "Aborted by operator"

            db.add(MissionEvent(
                mission_id=mission.id,
                event_type="mission_aborted",
                actor="operator",
                details={"aborted_by_state": result["previous_state"]},
            ))
            db.commit()
            result["new_state"] = "aborted"
            AuditLogger.log("MISSION_ABORTED", {"mission_id": mission_id})

            # Close any open decision chains with the abort outcome
            self._close_decision_chains(
                db=db,
                mission_id=mission_id,
                summary="Mission aborted by operator (external API)",
                payload={
                    "final_state": "aborted",
                    "aborted_by": "operator",
                    "previous_state": result["previous_state"],
                },
            )
        except Exception as e:
            logger.exception("Abort failed for %s", mission_id)
            db.rollback()
            result["error"] = str(e)
        finally:
            db.close()
        return result


    # ------------------------------------------------------------------
    # Phase 8.3 — swarm policy evaluation
    # ------------------------------------------------------------------
    def evaluate_swarm_policy(
        self,
        mission_id: str,
        telemetry_by_vehicle: Dict[str, Dict[str, Any]],
        comms_last_seen: Dict[str, float],
        now: float,
        ground_origin: Optional[Dict[str, float]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Evaluate swarm policy for the fleet that contains this mission's
        vehicles. Returns a list of PolicyAction dicts. The caller is
        responsible for turning them into commands + audit nodes.
        """
        db = SessionLocal()
        try:
            mission = db.query(Mission).filter(Mission.id == mission_id).first()
            if not mission:
                return []
            assigned = set(mission.assigned_vehicles or [])
        finally:
            db.close()

        # Find the fleet that overlaps this mission's vehicles
        fleet = None
        for f in fleet_registry.all():
            if set(f.get_vehicle_ids()) & assigned:
                fleet = f
                break

        if fleet is None:
            return []

        # Recent effector events come from the mission's own event log
        effector_events: List[Dict[str, Any]] = []
        db = SessionLocal()
        try:
            recent = (
                db.query(MissionEvent)
                .filter(
                    MissionEvent.mission_id == mission_id,
                    MissionEvent.event_type == "effector_fired",
                )
                .order_by(MissionEvent.timestamp.desc())
                .limit(20)
                .all()
            )
            for e in recent:
                d = e.details or {}
                ts = e.timestamp.timestamp() if e.timestamp else 0.0
                effector_events.append({
                    "vehicle_id": d.get("vehicle_id"),
                    "effector_id": d.get("effector_id"),
                    "timestamp": ts,
                })
        finally:
            db.close()

        actions = self.swarm_policy.evaluate(
            fleet=fleet,
            telemetry=telemetry_by_vehicle,
            comms_last_seen=comms_last_seen,
            now=now,
            active_effector_events=effector_events,
            ground_origin=ground_origin,
        )

        # Log each action as a mission event AND append to the fleet
        # event buffer so the Fleet page feed sees it immediately.
        if actions:
            from backend.services.fleet_service import fleet_service
            for a in actions:
                fleet_service.append_event(
                    fleet_id=fleet.id,
                    kind=a.kind,
                    vehicle_id=a.vehicle_id,
                    reason=a.reason,
                    details=a.parameters,
                    actor="swarm_policy",
                )
            db = SessionLocal()
            try:
                for a in actions:
                    self._log_event(
                        db, mission_id, "swarm_policy_action", "system", a.to_dict(),
                    )
                    # Append to any open decision chain
                    try:
                        chains = decision_audit_service.list_chains(
                            db=db, mission_id=mission_id, limit=5,
                        )
                        for chain in chains["items"]:
                            if not decision_audit_service.is_closed(
                                db, chain["decision_id"],
                            ):
                                decision_audit_service.append_node(
                                    db=db,
                                    decision_id=chain["decision_id"],
                                    node_type=NODE_EXECUTION,
                                    summary=f"Swarm policy: {a.kind} on {a.vehicle_id}",
                                    payload=a.to_dict(),
                                )
                    except Exception:
                        logger.exception("failed to append swarm policy node")
            finally:
                db.close()

        return [a.to_dict() for a in actions]

    # ------------------------------------------------------------------
    # Phase 8.4 — reallocation request API
    # ------------------------------------------------------------------
    def request_reallocation(self, mission_id: str, reason: str) -> bool:
        """
        Signal that a mission should re-run its allocation before the
        next task boundary. Returns True if the mission is running.

        This is the request layer. The re-dispatch itself happens in
        _run_vehicle_plan when the flag is present. Full mid-flight
        re-execution (dropping already-running tasks and re-issuing
        commands) is a Phase 8.4 follow-up.
        """
        if mission_id not in self._running_missions:
            return False

        self._reallocation_requests[mission_id] = {
            "reason": reason,
            "requested_at": utcnow().isoformat(),
        }
        logger.info(
            "Reallocation requested for mission %s: %s", mission_id, reason,
        )
        return True

    def is_reallocation_pending(self, mission_id: str) -> bool:
        return mission_id in self._reallocation_requests


# Module-level singleton
mce_service = MCEService()

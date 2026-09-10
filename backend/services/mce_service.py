"""
Mission Control Engine — background executor.

Drives a simulation vehicle through a mission task graph.
Runs in-process with FastAPI. Single mission per task for now,
but the loop is written to be extended for concurrent missions.
"""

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
from src.mce.llm.advisor import MissionAdvisor
from src.governance.audit_logger import AuditLogger


logger = logging.getLogger("mce.service")


class MCEService:
    """Background mission executor."""

    def __init__(self, api_base: str = "http://localhost:8001"):
        self.api_base = api_base
        self.pcs = MissionPCS()
        self.advisor = MissionAdvisor()
        self._running_missions: Dict[str, asyncio.Task] = {}
        self._paused: Dict[str, bool] = {}
        self._aborted: Dict[str, bool] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start_mission(self, mission_id: str, token: str) -> bool:
        if mission_id in self._running_missions:
            return False
        task = asyncio.create_task(self._run_mission(mission_id, token))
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
    # Main mission loop
    # ------------------------------------------------------------------
    async def _run_mission(self, mission_id: str, token: str):
        db: Session = SessionLocal()
        try:
            mission = db.query(Mission).filter(Mission.id == mission_id).first()
            if not mission:
                logger.error("Mission %s not found", mission_id)
                return

            self._log_event(db, mission_id, "mission_start", "system", {
                "vehicle_ids": mission.assigned_vehicles,
            })

            mission.state = MissionState.EXECUTING
            mission.started_at = datetime.utcnow()
            db.commit()

            vehicle_id = (mission.assigned_vehicles or [None])[0]
            if not vehicle_id:
                self._fail_mission(db, mission, "No vehicle assigned")
                return

            plan = mission.plan or []
            constraints = mission.constraints or {}

            # Sort by order_index and execute sequentially
            ordered_tasks = sorted(plan, key=lambda t: t.get("order_index", 0))

            for task_def in ordered_tasks:
                if self._aborted.get(mission_id):
                    self._log_event(db, mission_id, "mission_aborted", "system", {})
                    mission.state = MissionState.ABORTED
                    mission.completed_at = datetime.utcnow()
                    db.commit()
                    # Send abort to vehicle
                    await self._send_vehicle_command(vehicle_id, "abort", {}, token)
                    return

                while self._paused.get(mission_id):
                    await asyncio.sleep(1)

                # Create or fetch the MissionTask row
                task_row = self._ensure_task_row(db, mission_id, task_def)
                if task_row.state == TaskState.COMPLETED:
                    continue

                task_row.state = TaskState.RUNNING
                task_row.started_at = datetime.utcnow()
                db.commit()
                self._log_event(db, mission_id, "task_start", "system", {
                    "task_type": task_row.task_type,
                    "order_index": task_row.order_index,
                    "parameters": task_row.parameters,
                })

                success = await self._execute_task(
                    db, mission, task_row, vehicle_id, constraints, token
                )

                if not success:
                    # Task failed
                    task_row.state = TaskState.FAILED
                    task_row.completed_at = datetime.utcnow()
                    db.commit()
                    self._fail_mission(db, mission, f"Task {task_row.order_index} failed")
                    return

                task_row.state = TaskState.COMPLETED
                task_row.completed_at = datetime.utcnow()
                db.commit()
                self._log_event(db, mission_id, "task_end", "system", {
                    "task_type": task_row.task_type,
                    "order_index": task_row.order_index,
                })

            mission.state = MissionState.COMPLETED
            mission.completed_at = datetime.utcnow()
            db.commit()
            self._log_event(db, mission_id, "mission_completed", "system", {})
            AuditLogger.log("MISSION_COMPLETED", {"mission_id": mission_id})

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

        # Map task_type to vehicle command
        if ttype == "takeoff":
            cmd = "takeoff"
            cmd_params = {"altitude": params.get("altitude", 10.0)}
        elif ttype == "navigate":
            cmd = "navigate"
            cmd_params = {
                "x": params.get("x", 0),
                "y": params.get("y", 0),
                "z": params.get("z", 10),
            }
        elif ttype == "hover":
            cmd = "hover"
            cmd_params = {}
        elif ttype == "land":
            cmd = "land"
            cmd_params = {}
        else:
            logger.warning("Unknown task type: %s", ttype)
            return False

        # Send command
        ok = await self._send_vehicle_command(vehicle_id, cmd, cmd_params, token)
        if not ok:
            return False

        # Wait for completion (poll telemetry)
        result = await self._wait_for_task_completion(
            db, mission, task_row, vehicle_id, constraints, token
        )
        return result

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
    ) -> bool:
        max_wait = 120.0   # seconds per task hard cap
        elapsed = 0.0
        poll_interval = 1.0
        pcs_check_interval = 2.0
        last_pcs_check = 0.0

        while elapsed < max_wait:
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

            if self._aborted.get(mission.id):
                return False

            telemetry = await self._get_telemetry(vehicle_id, token)
            if telemetry is None:
                return False

            # Task completion check
            if task_row.task_type == "takeoff":
                if telemetry["status"] == "hovering" and telemetry["position"]["z"] >= task_row.parameters.get("altitude", 10.0) - 1.0:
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

            # Vehicle failed mid-task
            if telemetry["status"] == "failed":
                self._log_event(db, mission.id, "vehicle_failure", "system", {
                    "vehicle_id": vehicle_id,
                    "telemetry": telemetry,
                })
                return False

            # Periodic PCS re-validation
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
                    self._log_event(db, mission.id, "constraint_violation", "system", pcs_result)
                    # Ask LLM for mitigations
                    advice = self.advisor.suggest_mitigations(
                        pcs_result["violations"],
                        {"mission_id": mission.id, "remaining_tasks": len(remaining),
                         "telemetry": telemetry},
                    )
                    self._log_event(db, mission.id, "llm_advice", "llm", advice)
                    # Pause the mission
                    mission.state = MissionState.PAUSED
                    db.commit()
                    self._paused[mission.id] = True
                    logger.warning("Mission %s paused due to constraint violation", mission.id)

        # Timed out
        self._log_event(db, mission.id, "task_timeout", "system", {
            "task_order_index": task_row.order_index,
            "elapsed": elapsed,
        })
        return False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _ensure_task_row(self, db: Session, mission_id: str, task_def: Dict[str, Any]) -> MissionTask:
        existing = db.query(MissionTask).filter(
            MissionTask.mission_id == mission_id,
            MissionTask.order_index == task_def["order_index"],
        ).first()
        if existing:
            return existing
        row = MissionTask(
            id=task_def.get("id"),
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
                return r.status_code == 200
        except Exception as e:
            logger.error("Failed to send command: %s", e)
            return False

    async def _get_telemetry(self, vehicle_id: str, token: str) -> Optional[Dict[str, Any]]:
        url = f"{self.api_base}/sim/vehicles/{vehicle_id}/telemetry"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.get(url, headers=headers)
                if r.status_code == 200:
                    return r.json()
        except Exception as e:
            logger.error("Telemetry fetch failed: %s", e)
        return None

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

    def _fail_mission(self, db: Session, mission: Mission, reason: str):
        mission.state = MissionState.FAILED
        mission.error_message = reason
        mission.completed_at = datetime.utcnow()
        db.commit()
        self._log_event(db, mission.id, "mission_failed", "system", {"reason": reason})
        AuditLogger.log("MISSION_FAILED", {"mission_id": mission.id, "reason": reason})


# Module-level singleton
mce_service = MCEService()

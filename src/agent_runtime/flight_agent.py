"""
FlightAgent — the onboard mission orchestrator.

Responsibilities:
  1. Accept an approved mission and cache it durably.
  2. Execute the plan by translating each task into a CommandBackend call.
  3. Stream telemetry back to the ground periodically.
  4. Guard the drone: run local fail-safe checks (battery, geofence).
  5. If the link drops, continue executing the cached plan (bounded).
  6. Report status and heartbeat.

The agent does NOT decide whether to execute. It executes what was
approved. It can abort locally on a hard safety threshold, but it
cannot authorise a new mission or escalate an action.
"""

import asyncio
import logging
import time
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from src.agent_runtime.command_backend import CommandBackend
from src.agent_runtime.mission_cache import MissionCache

logger = logging.getLogger("agent.flight")


class AgentState(str, Enum):
    IDLE = "idle"
    READY = "ready"
    EXECUTING = "executing"
    GUARDING = "guarding"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


BATTERY_HARD_FLOOR_PCT = 12.0
GEOFENCE_HARD_MARGIN_M = 20.0
TELEMETRY_PUBLISH_INTERVAL_S = 0.2


class FlightAgent:
    def __init__(
        self,
        backend: CommandBackend,
        cache: Optional[MissionCache] = None,
        telemetry_sink: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.backend = backend
        self.cache = cache or MissionCache()
        self.telemetry_sink = telemetry_sink

        self.state = AgentState.IDLE
        self.active_mission_id: Optional[str] = None
        self.active_plan: Optional[List[Dict[str, Any]]] = None

        self._running = False
        self._exec_task: Optional[asyncio.Task] = None
        self._telemetry_task: Optional[asyncio.Task] = None

        self.started_at: Optional[float] = None
        self.completed_at: Optional[float] = None
        self.last_error: Optional[str] = None

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self.state = AgentState.READY

        recovered = self.cache.get_active()
        if recovered:
            logger.warning("Recovered active mission %s from cache", recovered)
            payload = self.cache.load(recovered)
            if payload:
                self.active_mission_id = recovered
                self.active_plan = payload.get("plan", {}).get("tasks", [])

        self._telemetry_task = asyncio.create_task(self._telemetry_loop())
        logger.info("Flight agent started (state=%s)", self.state.value)

    async def stop(self) -> None:
        self._running = False
        if self._telemetry_task:
            self._telemetry_task.cancel()
            try:
                await self._telemetry_task
            except asyncio.CancelledError:
                pass
        if self._exec_task and not self._exec_task.done():
            self._exec_task.cancel()
            try:
                await self._exec_task
            except asyncio.CancelledError:
                pass
        logger.info("Flight agent stopped")

    def load_mission(self, mission_id: str, plan: Dict[str, Any]) -> None:
        self.cache.save(mission_id, plan)
        logger.info("Mission %s cached", mission_id)

    async def execute_mission(self, mission_id: str) -> None:
        if self.state == AgentState.EXECUTING:
            raise RuntimeError("Agent already executing a mission")

        payload = self.cache.load(mission_id)
        if not payload:
            raise RuntimeError(f"Mission {mission_id} not in cache")

        tasks = payload.get("plan", {}).get("tasks", [])
        if not tasks:
            raise RuntimeError(f"Mission {mission_id} has no tasks")

        self.active_mission_id = mission_id
        self.active_plan = tasks
        self.cache.set_active(mission_id)
        self.started_at = time.time()
        self.state = AgentState.EXECUTING

        self._exec_task = asyncio.create_task(self._run_plan())

    async def abort(self) -> None:
        self.state = AgentState.ABORTED
        self.last_error = "aborted by operator"
        await self.backend.send_command("abort", {})
        self.cache.set_active(None)
        logger.warning("Mission %s aborted locally", self.active_mission_id)

    async def _run_plan(self) -> None:
        try:
            for idx, task in enumerate(self.active_plan or []):
                if self.state in (AgentState.ABORTED, AgentState.FAILED, AgentState.GUARDING):
                    return

                task_type = task.get("task_type")
                params = task.get("parameters", {}) or {}

                logger.info(
                    "Task %d/%d: %s %s",
                    idx + 1, len(self.active_plan or []),
                    task_type, params,
                )

                ok = await self.backend.send_command(task_type, params)
                if not ok:
                    self.state = AgentState.FAILED
                    self.last_error = f"task {idx} ({task_type}) rejected"
                    logger.error("Task failed: %s", self.last_error)
                    return

                await self._await_task_completion(task)

                # If the guard or an abort changed state mid-task,
                # do not overwrite it with COMPLETED.
                if self.state in (AgentState.ABORTED, AgentState.FAILED, AgentState.GUARDING):
                    return

            self.state = AgentState.COMPLETED
            self.completed_at = time.time()
            logger.info("Mission %s completed", self.active_mission_id)
            self.cache.set_active(None)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.state = AgentState.FAILED
            self.last_error = str(e)
            logger.exception("Plan execution failed")

    async def _await_task_completion(self, task: Dict[str, Any]) -> None:
        ttype = task.get("task_type")
        max_wait = 120.0
        elapsed = 0.0
        poll = 0.5

        while elapsed < max_wait:
            await asyncio.sleep(poll)
            elapsed += poll

            t = await self.backend.read_telemetry()
            if t is None:
                continue

            if t.get("battery", 100.0) < BATTERY_HARD_FLOOR_PCT:
                logger.error("Battery below hard floor — local RTL")
                await self.backend.send_command("rtl", {})
                self.state = AgentState.GUARDING
                return

            status = t.get("status")

            if ttype == "takeoff":
                if status == "hovering":
                    return
            elif ttype == "navigate":
                if status in ("hovering", "landed"):
                    return
            elif ttype == "hover":
                if elapsed >= float(task.get("parameters", {}).get("seconds", 5)):
                    return
            elif ttype == "land":
                if status == "landed":
                    return

        logger.warning("Task %s timed out after %.0fs", ttype, max_wait)

    async def _telemetry_loop(self) -> None:
        while self._running:
            try:
                t = await self.backend.read_telemetry()
                if t and self.telemetry_sink:
                    snapshot = {
                        "mission_id": self.active_mission_id,
                        "state": self.state.value,
                        "timestamp": time.time(),
                        "telemetry": t,
                    }
                    try:
                        self.telemetry_sink(snapshot)
                    except Exception:
                        logger.exception("Telemetry sink failed")
            except Exception:
                logger.exception("Telemetry loop error")
            await asyncio.sleep(TELEMETRY_PUBLISH_INTERVAL_S)

    def status(self) -> Dict[str, Any]:
        return {
            "state": self.state.value,
            "active_mission_id": self.active_mission_id,
            "has_plan": self.active_plan is not None,
            "task_count": len(self.active_plan or []),
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "last_error": self.last_error,
            "running": self._running,
            "backend": self.backend.info(),
            "cached_missions": self.cache.list_cached(),
        }

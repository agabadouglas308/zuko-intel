"""
PerceptionWatcher — background service that reacts to new threats.

Polls the perception_events table every WATCH_INTERVAL seconds for
events classified as suspicious or hostile that have not yet been
processed. For each, calls the ReactiveMissionProposer to create a
governed response mission (state: awaiting_approval).

Design:
- Runs as an asyncio task alongside the simulation tick loop.
- Maintains an in-memory set of processed event IDs to avoid
  re-processing. This is process-local; on restart, existing
  awaiting_approval missions are visible in the UI and the operator
  can act on them.
- Never auto-approves or auto-executes. Every proposal goes through
  the existing governance pipeline.
- Fail-soft: any exception in the loop is logged and the loop
  continues.
"""

import asyncio
import logging
from typing import Optional

from backend.database import SessionLocal
from backend.models import PerceptionEvent
from backend.services.reactive_mission_proposer import (
    reactive_mission_proposer,
    ReactiveMissionProposerError,
)
from src.governance.audit_logger import AuditLogger

logger = logging.getLogger("perception.watcher")


WATCH_INTERVAL_SECONDS = 5.0
WATCHED_THREAT_LEVELS = ("suspicious", "hostile")


class PerceptionWatcher:
    def __init__(self):
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._processed_event_ids: set = set()
        self._default_policy = "critical_infrastructure"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def start(self):
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("Perception watcher started (interval=%.1fs)", WATCH_INTERVAL_SECONDS)

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Perception watcher stopped")

    # ------------------------------------------------------------------
    # Loop
    # ------------------------------------------------------------------
    async def _loop(self):
        from sqlalchemy.exc import OperationalError
        from backend.services.db_watchdog import (
            db_watchdog, DB_DOWN_BACKOFF_SECONDS,
        )
        while self._running:
            try:
                await self._tick()
                db_watchdog.note_success()
                await asyncio.sleep(WATCH_INTERVAL_SECONDS)
            except OperationalError as e:
                db_watchdog.note_failure(e)
                await asyncio.sleep(DB_DOWN_BACKOFF_SECONDS)
            except Exception:
                logger.exception("Perception watcher tick failed")
                await asyncio.sleep(WATCH_INTERVAL_SECONDS)

    async def _tick(self):
        db = SessionLocal()
        try:
            # Find unprocessed threat events
            events = (
                db.query(PerceptionEvent)
                .filter(PerceptionEvent.threat_level.in_(WATCHED_THREAT_LEVELS))
                .filter(PerceptionEvent.mission_id.is_(None))
                .filter(PerceptionEvent.status.in_(["new", "tracking", "escalated"]))
                .order_by(PerceptionEvent.timestamp.desc())
                .limit(20)
                .all()
            )

            for event in events:
                if event.id in self._processed_event_ids:
                    continue
                await self._process_event(db, event)
                self._processed_event_ids.add(event.id)

            # Cap the set to avoid unbounded growth
            if len(self._processed_event_ids) > 5000:
                self._processed_event_ids = set(list(self._processed_event_ids)[-2000:])

        finally:
            db.close()

    async def _process_event(self, db, event):
        """Attempt to propose a response mission for one event."""
        # Find a healthy vehicle
        vehicle_id = self._pick_vehicle()
        if not vehicle_id:
            logger.warning(
                "No healthy vehicle available for event %s — skipping",
                event.id,
            )
            AuditLogger.log("REACTIVE_NO_VEHICLE", {"event_id": event.id})
            return

        # Call the proposer
        try:
            result = reactive_mission_proposer.propose(
                db=db,
                event_id=event.id,
                policy_name=self._default_policy,
                context=None,
                current_user=None,
                default_vehicle_id=vehicle_id,
            )
        except ReactiveMissionProposerError as e:
            logger.warning("Proposal rejected for event %s: %s", event.id, e)
            AuditLogger.log("REACTIVE_PROPOSAL_REJECTED", {
                "event_id": event.id,
                "reason": str(e),
            })
            return

        if result.get("mission"):
            logger.info(
                "Reactive proposal created: event=%s mission=%s tier=%s",
                event.id,
                result["mission"]["id"],
                result["proposal"]["tier"],
            )
        else:
            logger.info(
                "Reactive proposal no-op: event=%s tier=%s",
                event.id,
                result["proposal"]["tier"],
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _pick_vehicle(self) -> Optional[str]:
        """Return the ID of an available vehicle, or None."""
        try:
            from backend.services.simulation_service import simulation_manager
            for vid in simulation_manager.list_vehicles():
                v = simulation_manager.get_vehicle(vid)
                if not v:
                    continue
                if v.status in ("idle", "landed"):
                    if v.battery > 30.0 and v.gps_ok and v.motor_ok:
                        return vid
        except Exception:
            logger.exception("Vehicle selection failed")
        return None

    # ------------------------------------------------------------------
    # Introspection (for tests)
    # ------------------------------------------------------------------
    def status(self):
        return {
            "running": self._running,
            "processed_events": len(self._processed_event_ids),
            "watch_interval_s": WATCH_INTERVAL_SECONDS,
            "watched_threat_levels": list(WATCHED_THREAT_LEVELS),
            "default_policy": self._default_policy,
        }


perception_watcher = PerceptionWatcher()

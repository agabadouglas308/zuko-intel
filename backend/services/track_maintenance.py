"""
TrackMaintenanceService — periodic housekeeping for tracks.

Runs on a background loop. Responsibilities:
  1. Transition stale NEW/TRACKING tracks to LOST (no update in N seconds).
  2. Transition LOST tracks to RESOLVED after a longer window.
  3. Promote NEW → TRACKING when a track has enough updates.

Kept separate from the perception watcher so the two loops can be
tuned and restarted independently.
"""
import asyncio
import logging
from datetime import datetime, timezone, timedelta

from backend.database import SessionLocal
from backend.models import TrackModel
from src.tracks import TrackStatus

logger = logging.getLogger("tracks.maintenance")


class TrackMaintenanceService:
    def __init__(
        self,
        tick_interval_s: float = 15.0,
        lost_after_s: int = 60,
        resolved_after_s: int = 900,   # 15 min in LOST before RESOLVED
        promote_min_updates: int = 2,
    ):
        self.tick_interval_s = tick_interval_s
        self.lost_after_s = lost_after_s
        self.resolved_after_s = resolved_after_s
        self.promote_min_updates = promote_min_updates
        self._task: asyncio.Task | None = None
        self._running = False

    async def start(self):
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info(
            "Track maintenance started (tick=%.0fs, lost_after=%ds, resolved_after=%ds)",
            self.tick_interval_s, self.lost_after_s, self.resolved_after_s,
        )

    async def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self):
        from sqlalchemy.exc import OperationalError
        from backend.services.db_watchdog import (
            db_watchdog, DB_DOWN_BACKOFF_SECONDS,
        )
        while self._running:
            try:
                await self._tick()
                db_watchdog.note_success()
                await asyncio.sleep(self.tick_interval_s)
            except OperationalError as e:
                db_watchdog.note_failure(e)
                await asyncio.sleep(DB_DOWN_BACKOFF_SECONDS)
            except Exception:
                logger.exception("Track maintenance tick failed")
                await asyncio.sleep(self.tick_interval_s)

    async def _tick(self):
        now = datetime.now(timezone.utc)
        lost_cutoff = now - timedelta(seconds=self.lost_after_s)
        resolved_cutoff = now - timedelta(seconds=self.resolved_after_s)

        db = SessionLocal()
        try:
            # 1. NEW with enough updates → TRACKING
            promoted = 0
            for row in (
                db.query(TrackModel)
                .filter(TrackModel.status == TrackStatus.NEW.value)
                .filter(TrackModel.update_count >= self.promote_min_updates)
                .all()
            ):
                row.status = TrackStatus.TRACKING.value
                promoted += 1

            # 2. NEW/TRACKING stale → LOST
            lost = 0
            for row in (
                db.query(TrackModel)
                .filter(TrackModel.status.in_([TrackStatus.NEW.value, TrackStatus.TRACKING.value]))
                .filter(TrackModel.last_seen < lost_cutoff)
                .all()
            ):
                row.status = TrackStatus.LOST.value
                lost += 1

            # 3. LOST stale → RESOLVED
            resolved = 0
            for row in (
                db.query(TrackModel)
                .filter(TrackModel.status == TrackStatus.LOST.value)
                .filter(TrackModel.last_seen < resolved_cutoff)
                .all()
            ):
                row.status = TrackStatus.RESOLVED.value
                resolved += 1

            if promoted or lost or resolved:
                db.commit()
                logger.info(
                    "Track maintenance: promoted=%d lost=%d resolved=%d",
                    promoted, lost, resolved,
                )
        finally:
            db.close()


track_maintenance = TrackMaintenanceService()

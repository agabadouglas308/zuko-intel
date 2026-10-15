"""
Startup recovery for orphaned missions.

A mission is considered orphaned if:
  - It is in state EXECUTING or PAUSED
  - Its last_heartbeat (or started_at if no heartbeat) is older than STALE_SECONDS

Orphaned missions are transitioned to FAILED with a clear reason and a
mission_failed event so downstream tooling can see why.
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict
from src.util.time import utcnow

from sqlalchemy.exc import OperationalError

logger = logging.getLogger("recovery.service")

# A running mission is expected to heartbeat at least this often.
# Anything beyond this threshold is considered orphaned.
STALE_SECONDS = 120


class RecoveryService:
    def __init__(self):
        pass

    def recover_orphaned_missions(self) -> List[Dict]:
        """Called once on backend startup."""
        from backend.database import SessionLocal
        from backend.models import (
            MissionV2 as Mission,
            MissionEventV2 as MissionEvent,
            MissionState,
        )

        db = SessionLocal()
        recovered: List[Dict] = []
        try:
            cutoff = utcnow() - timedelta(seconds=STALE_SECONDS)

            orphans = (
                db.query(Mission)
                .filter(Mission.state.in_([MissionState.EXECUTING, MissionState.PAUSED]))
                .all()
            )

            for m in orphans:
                # Use heartbeat if available, else started_at, else created_at
                last_seen = m.last_heartbeat or m.started_at or m.created_at
                if last_seen is None:
                    continue
                # SQLite returns naive datetimes; Postgres returns aware.
                # Normalize to naive UTC for the comparison.
                if last_seen.tzinfo is not None:
                    last_seen = last_seen.replace(tzinfo=None)

                if last_seen > cutoff:
                    # Mission is genuinely still running (unlikely on startup,
                    # but possible if we restarted very fast).
                    logger.info(
                        "Mission %s is recent (last_seen=%s) — leaving alone",
                        m.id, last_seen.isoformat(),
                    )
                    continue

                age = (utcnow() - last_seen).total_seconds()
                reason = (
                    f"Backend restarted while mission was in '{m.state.value}' state "
                    f"(last activity {age:.0f}s ago)"
                )

                # Emit an event first (so the timeline shows why)
                db.add(MissionEvent(
                    mission_id=m.id,
                    event_type="mission_recovered_as_failed",
                    actor="system",
                    details={"reason": reason, "last_seen": last_seen.isoformat()},
                ))

                # Transition
                m.state = MissionState.FAILED
                m.error_message = reason
                m.completed_at = utcnow()

                recovered.append({
                    "mission_id": m.id,
                    "name": m.name,
                    "previous_state": m.state.value if m.state else "?",
                    "reason": reason,
                })
                logger.warning("Recovered orphaned mission %s: %s", m.id, reason)

            if recovered:
                db.commit()
                logger.info("Recovered %d orphaned missions", len(recovered))
            else:
                logger.info("No orphaned missions found")

        except OperationalError:
            # DB is unreachable. Do not log a traceback — the startup
            # wrapper in main.py will retry and log the final failure.
            # Re-raise so the caller can decide what to do.
            db.rollback()
            raise
        except Exception:
            logger.exception("Mission recovery failed")
            db.rollback()
        finally:
            db.close()

        return recovered


recovery_service = RecoveryService()

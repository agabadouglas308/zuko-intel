"""
FleetService — persistence layer for fleets and fleet events.

Replaces the in-memory FleetRegistry as the source of truth. The
in-memory registry still exists (it caches for fast reads), but it is
now a cache backed by the DB.

On backend startup, load_all() rehydrates the cache from Postgres.
On mutation, the DB is written first and the cache is updated second.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from backend.database import SessionLocal
from backend.models import FleetModel, FleetEventModel
from src.fleet import Fleet, FleetMember, fleet_registry
from src.fleet.events import FleetEventBuffer, fleet_event_buffer

logger = logging.getLogger("fleet.service")


class FleetService:
    # ------------------------------------------------------------------
    # Rehydration on startup
    # ------------------------------------------------------------------
    def load_all(self) -> int:
        """Load all fleets from the DB into the in-memory registry."""
        db = SessionLocal()
        count = 0
        try:
            rows = db.query(FleetModel).all()
            fleet_registry.clear()
            for row in rows:
                fleet = self._row_to_fleet(row)
                fleet_registry.register(fleet)
                count += 1
            logger.info("Rehydrated %d fleets from DB", count)

            # Rehydrate recent events into the buffer (last 100 per fleet)
            event_rows = (
                db.query(FleetEventModel)
                .order_by(FleetEventModel.ts.desc())
                .limit(1000)
                .all()
            )
            for r in reversed(event_rows):
                fleet_event_buffer.append(
                    fleet_id=r.fleet_id,
                    kind=r.kind,
                    vehicle_id=r.vehicle_id,
                    reason=r.reason or "",
                    details=r.details or {},
                    actor=r.actor or "swarm_policy",
                    id=r.id,
                    ts=r.ts.timestamp() if r.ts else None,
                )
        finally:
            db.close()
        return count

    # ------------------------------------------------------------------
    # Mutations
    # ------------------------------------------------------------------
    def save_fleet(self, fleet: Fleet) -> Fleet:
        """Upsert a fleet to the DB and register it in memory."""
        db = SessionLocal()
        try:
            row = db.query(FleetModel).filter(FleetModel.id == fleet.id).first()
            members_payload = [
                {"vehicle_id": m.vehicle_id, "role": m.role, "metadata": m.metadata}
                for m in fleet.members
            ]
            if row is None:
                row = FleetModel(
                    id=fleet.id,
                    name=fleet.name,
                    parent_fleet_id=fleet.parent_fleet_id,
                    members=members_payload,
                    fleet_metadata=fleet.metadata,
                )
                db.add(row)
            else:
                row.name = fleet.name
                row.parent_fleet_id = fleet.parent_fleet_id
                row.members = members_payload
                row.fleet_metadata = fleet.metadata
            db.commit()
        finally:
            db.close()

        fleet_registry.register(fleet)
        return fleet

    def delete_fleet(self, fleet_id: str) -> bool:
        db = SessionLocal()
        try:
            deleted = (
                db.query(FleetModel)
                .filter(FleetModel.id == fleet_id)
                .delete()
            )
            db.commit()
        finally:
            db.close()

        if deleted:
            fleet_registry.unregister(fleet_id)
            return True
        return False

    def append_event(
        self,
        fleet_id: str,
        kind: str,
        vehicle_id: str,
        reason: str,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "swarm_policy",
    ):
        """Write a fleet event to the DB and the in-memory buffer."""
        # Buffer first — the buffer generates the id + timestamp
        ev = fleet_event_buffer.append(
            fleet_id=fleet_id,
            kind=kind,
            vehicle_id=vehicle_id,
            reason=reason,
            details=details or {},
            actor=actor,
        )

        db = SessionLocal()
        try:
            row = FleetEventModel(
                id=ev.id,
                fleet_id=fleet_id,
                ts=datetime.fromtimestamp(ev.ts, tz=timezone.utc),
                kind=kind,
                vehicle_id=vehicle_id,
                reason=reason,
                details=details or {},
                actor=actor,
            )
            db.add(row)
            db.commit()
        except Exception:
            logger.exception("Failed to persist fleet event %s", ev.id)
        finally:
            db.close()

        return ev

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def list_events(
        self,
        fleet_id: str,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        Read events for a fleet from the DB, newest first.

        The DB is the source of truth; the in-memory buffer is
        best-effort and may have missed an append or been cleared.
        """
        db = SessionLocal()
        try:
            rows = (
                db.query(FleetEventModel)
                .filter(FleetEventModel.fleet_id == fleet_id)
                .order_by(FleetEventModel.ts.desc())
                .limit(limit)
                .all()
            )
            return [self._row_to_event_dict(r) for r in rows]
        finally:
            db.close()

    @staticmethod
    def _row_to_event_dict(r: FleetEventModel) -> Dict[str, Any]:
        ts_float = r.ts.timestamp() if r.ts else 0.0
        return {
            "id": r.id,
            "fleet_id": r.fleet_id,
            "ts": ts_float,
            "kind": r.kind,
            "vehicle_id": r.vehicle_id,
            "reason": r.reason or "",
            "details": r.details or {},
            "actor": r.actor or "swarm_policy",
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_fleet(row: FleetModel) -> Fleet:
        f = Fleet(
            id=row.id,
            name=row.name,
            parent_fleet_id=row.parent_fleet_id,
            metadata=dict(row.fleet_metadata or {}),
        )
        for m in (row.members or []):
            f.members.append(FleetMember.from_dict(m))
        return f


fleet_service = FleetService()

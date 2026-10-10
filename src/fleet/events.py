"""
FleetEventBuffer — in-memory ring buffer of swarm policy events.

Mirrors the pattern the MCE uses for mission events but stays in
memory for two reasons:
  1. Swarm policy actions don't need durable storage for a demo.
  2. The buffer survives across mission boundaries, so a leader
     handoff during mission A stays visible while mission B runs.

Populated by:
  - mce_service.evaluate_swarm_policy() — appends every PolicyAction
  - POST /fleet/{id}/simulate — demo-only manual injection

Read by:
  - GET /fleet/{id}/events

This module is pure. Thread-safe. Testable in isolation.
"""
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from threading import Lock
from typing import Any, Dict, List, Optional


@dataclass
class FleetEvent:
    id: str
    fleet_id: str
    ts: float
    kind: str                 # promote_leader | relay_position | hold_position
                              # | vehicle_handoff | reallocation_executed
                              # | fleet_deconfliction | effector_fired
    vehicle_id: str
    reason: str
    details: Dict[str, Any] = field(default_factory=dict)
    actor: str = "swarm_policy"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class FleetEventBuffer:
    def __init__(self, capacity: int = 500):
        self._bufs: Dict[str, deque] = {}
        self._lock = Lock()
        self.capacity = capacity

    def append(
        self,
        fleet_id: str,
        kind: str,
        vehicle_id: str,
        reason: str,
        details: Optional[Dict[str, Any]] = None,
        actor: str = "swarm_policy",
        id: Optional[str] = None,
        ts: Optional[float] = None,
    ) -> FleetEvent:
        """
        Append an event.

        `id` and `ts` are optional. When rehydrating from the DB,
        pass both so the buffer's entries match the persisted rows.
        Normal callers leave them unset — a fresh UUID + now() is used.
        """
        ev = FleetEvent(
            id=id or str(uuid.uuid4()),
            fleet_id=fleet_id,
            ts=ts if ts is not None else time.time(),
            kind=kind,
            vehicle_id=vehicle_id,
            reason=reason,
            details=dict(details or {}),
            actor=actor,
        )
        with self._lock:
            buf = self._bufs.setdefault(fleet_id, deque(maxlen=self.capacity))
            buf.append(ev)
        return ev

    def list(
        self,
        fleet_id: str,
        limit: int = 50,
        since_ts: Optional[float] = None,
    ) -> List[FleetEvent]:
        with self._lock:
            buf = self._bufs.get(fleet_id)
            items = list(buf) if buf else []
        if since_ts is not None:
            items = [e for e in items if e.ts > since_ts]
        items.sort(key=lambda e: -e.ts)
        return items[:limit]

    def clear(self, fleet_id: Optional[str] = None) -> None:
        with self._lock:
            if fleet_id is None:
                self._bufs.clear()
            else:
                self._bufs.pop(fleet_id, None)

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "fleets": len(self._bufs),
                "total": sum(len(b) for b in self._bufs.values()),
            }


fleet_event_buffer = FleetEventBuffer()

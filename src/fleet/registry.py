"""
FleetRegistry — in-memory registry of Fleets.

Mirrors the pattern of capability_registry: a module-level singleton
that other layers query. Optionally persisted to the DB by the
backend (backend/services/fleet_service.py will handle that later).
"""
import logging
import threading
from typing import Dict, List, Optional

from src.fleet.fleet import Fleet

logger = logging.getLogger("fleet.registry")


class FleetRegistry:
    def __init__(self):
        self._fleets: Dict[str, Fleet] = {}
        self._lock = threading.Lock()

    def register(self, fleet: Fleet) -> None:
        with self._lock:
            self._fleets[fleet.id] = fleet
            logger.info("Fleet registered: %s (%s, %d members)",
                        fleet.id, fleet.name, len(fleet.members))

    def unregister(self, fleet_id: str) -> bool:
        with self._lock:
            return self._fleets.pop(fleet_id, None) is not None

    def get(self, fleet_id: str) -> Optional[Fleet]:
        return self._fleets.get(fleet_id)

    def all(self) -> List[Fleet]:
        return list(self._fleets.values())

    def fleets_containing(self, vehicle_id: str) -> List[Fleet]:
        return [f for f in self._fleets.values()
                if f.get_member(vehicle_id) is not None]

    def clear(self) -> None:
        with self._lock:
            self._fleets.clear()

    def stats(self) -> Dict[str, int]:
        return {
            "fleets": len(self._fleets),
            "members_total": sum(len(f.members) for f in self._fleets.values()),
        }


fleet_registry = FleetRegistry()

"""
CapabilityRegistry — in-memory access to vehicle capability profiles.

Loads profiles from the DB and caches them. When a vehicle is created
or its capabilities change, the registry is updated.

The registry is the source of truth for the CommandTranslator.
"""

import logging
from typing import Dict, Optional

from src.capability.profile import CapabilityProfile

logger = logging.getLogger("capability.registry")


class CapabilityRegistry:
    def __init__(self):
        self._cache: Dict[str, CapabilityProfile] = {}

    def register(self, vehicle_id: str, profile: CapabilityProfile) -> None:
        self._cache[vehicle_id] = profile
        logger.info("Capability registered for %s: %s", vehicle_id, profile.summary())

    def get(self, vehicle_id: str) -> CapabilityProfile:
        if vehicle_id not in self._cache:
            # Lazy-load from the DB
            try:
                from backend.database import SessionLocal
                from backend.models import Vehicle
                db = SessionLocal()
                try:
                    v = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
                    if v and v.capabilities:
                        profile = CapabilityProfile.from_dict(v.capabilities)
                        self._cache[vehicle_id] = profile
                        return profile
                finally:
                    db.close()
            except Exception:
                logger.exception("Failed to load capability for %s", vehicle_id)

            # Fallback to a permissive quadcopter so nothing crashes
            fallback = CapabilityProfile.from_dict({"mobility": "quadcopter",
                                                    "can_hover": True,
                                                    "has_altitude_control": True})
            self._cache[vehicle_id] = fallback
            return fallback

        return self._cache[vehicle_id]

    def unregister(self, vehicle_id: str) -> None:
        self._cache.pop(vehicle_id, None)

    def all_ids(self):
        return list(self._cache.keys())

    def clear(self):
        self._cache.clear()

    def stats(self):
        by_mobility: Dict[str, int] = {}
        for p in self._cache.values():
            by_mobility[p.mobility] = by_mobility.get(p.mobility, 0) + 1
        return {
            "cached_vehicles": len(self._cache),
            "by_mobility": by_mobility,
        }


# Module-level singleton
capability_registry = CapabilityRegistry()

"""
MissionCache — durable local storage of approved mission plans.

The Flight Agent must survive a companion computer restart without
losing an approved mission. This module stores plans as JSON files
under a configurable directory, keyed by mission ID.

Design:
- Atomic writes (write to .tmp, then rename) so a crash mid-write
  never leaves a corrupt plan.
- Plans are signed with the hash of the plan payload, so the agent
  can detect tampering at load time.
- A single "active mission" pointer file tracks which mission is
  currently executing.
"""

import hashlib
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from src.util.time import utcnow

logger = logging.getLogger("agent.cache")

DEFAULT_CACHE_DIR = os.path.expanduser("~/.zukointel/missions")


class MissionCacheError(Exception):
    pass


class MissionCache:
    def __init__(self, cache_dir: str = DEFAULT_CACHE_DIR):
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)
        self._active_pointer = os.path.join(self.cache_dir, "active.json")

    # ------------------------------------------------------------------
    def save(self, mission_id: str, plan: Dict[str, Any]) -> None:
        """Atomically store a plan. Includes an integrity hash."""
        payload = {
            "mission_id": mission_id,
            "plan": plan,
            "saved_at": utcnow().isoformat() + "Z",
        }
        payload["integrity_hash"] = self._hash(payload)

        target = os.path.join(self.cache_dir, f"{mission_id}.json")
        tmp = target + ".tmp"

        with open(tmp, "w") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp, target)
        logger.info("Mission cached: %s (%d bytes)", mission_id, os.path.getsize(target))

    def load(self, mission_id: str) -> Optional[Dict[str, Any]]:
        path = os.path.join(self.cache_dir, f"{mission_id}.json")
        if not os.path.exists(path):
            return None

        with open(path) as f:
            payload = json.load(f)

        stored = payload.pop("integrity_hash", None)
        expected = self._hash(payload)
        if stored != expected:
            raise MissionCacheError(
                f"Integrity check failed for {mission_id}: "
                f"stored={stored} expected={expected}"
            )
        payload["integrity_hash"] = stored
        return payload

    def delete(self, mission_id: str) -> bool:
        path = os.path.join(self.cache_dir, f"{mission_id}.json")
        if os.path.exists(path):
            os.remove(path)
            return True
        return False

    def list_cached(self) -> List[str]:
        return [
            f[:-5]
            for f in os.listdir(self.cache_dir)
            if f.endswith(".json") and f != "active.json"
        ]

    # ------------------------------------------------------------------
    def set_active(self, mission_id: Optional[str]) -> None:
        """Mark a mission as the currently executing one (or clear)."""
        if mission_id is None:
            if os.path.exists(self._active_pointer):
                os.remove(self._active_pointer)
            return
        with open(self._active_pointer, "w") as f:
            json.dump({"mission_id": mission_id}, f)
        logger.info("Active mission set: %s", mission_id)

    def get_active(self) -> Optional[str]:
        if not os.path.exists(self._active_pointer):
            return None
        with open(self._active_pointer) as f:
            return json.load(f).get("mission_id")

    # ------------------------------------------------------------------
    @staticmethod
    def _hash(payload: Dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

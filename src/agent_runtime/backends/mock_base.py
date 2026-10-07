"""
MockBackendBase — shared behavior for all mock vehicle classes.

Each mock backend:
  - Takes a CapabilityProfile that declares what it can do.
  - Records every command it accepts.
  - Refuses any command the profile forbids (defense in depth — the
    translator should already have prevented this).
  - Returns realistic telemetry with status vocabulary appropriate to
    its vehicle class.
"""

import logging
from typing import Any, Dict, List, Tuple

from src.agent_runtime.command_backend import CommandBackend
from src.capability.profile import CapabilityProfile

logger = logging.getLogger("agent.backend.mock")


class MockBackendBase(CommandBackend):
    def __init__(self, vehicle_id: str, profile: CapabilityProfile):
        self.vehicle_id = vehicle_id
        self.profile = profile
        self.commands: List[Tuple[str, Dict[str, Any]]] = []
        self._status = "idle"
        self._battery = 100.0
        self._position = {"x": 0.0, "y": 0.0, "z": 0.0}

    async def send_command(self, action: str, params: Dict[str, Any]) -> bool:
        # Safety net: refuse commands the profile forbids.
        if not self.profile.supports(action):
            logger.warning(
                "%s refused command '%s' (not in profile)",
                self.vehicle_id, action,
            )
            return False
        self.commands.append((action, params or {}))
        self._apply(action, params or {})
        return True

    async def read_telemetry(self) -> Dict[str, Any]:
        return {
            "status": self._status,
            "battery": self._battery,
            "position": dict(self._position),
        }

    def info(self) -> Dict[str, Any]:
        return {
            "kind": self.__class__.__name__,
            "vehicle_id": self.vehicle_id,
            "mobility": self.profile.mobility,
            "commands_received": len(self.commands),
        }

    def reset(self) -> None:
        self.commands = []
        self._status = "idle"
        self._battery = 100.0
        self._position = {"x": 0.0, "y": 0.0, "z": 0.0}

    def _apply(self, action: str, params: Dict[str, Any]) -> None:
        # Subclasses override to update status and position.
        pass

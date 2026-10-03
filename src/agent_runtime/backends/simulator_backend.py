"""
SimulatorBackend — drives a VehicleSimulator in the local process.

Used by the Flight Agent when running against the ZukoIntel simulator.
In a real deployment this would be replaced by MavlinkBackend, and the
agent code above does not change.
"""

import logging
from typing import Any, Dict, Optional

from src.agent_runtime.command_backend import CommandBackend, CommandBackendError

logger = logging.getLogger("agent.backend.sim")


class SimulatorBackend(CommandBackend):
    def __init__(self, vehicle_id: str):
        self.vehicle_id = vehicle_id

    def _vehicle(self):
        from backend.services.simulation_service import simulation_manager
        v = simulation_manager.get_vehicle(self.vehicle_id)
        if not v:
            raise CommandBackendError(f"Vehicle {self.vehicle_id} not found")
        return v

    async def send_command(self, action: str, params: Dict[str, Any]) -> bool:
        try:
            v = self._vehicle()
        except CommandBackendError:
            return False

        try:
            result = v.command(action, params or {})
            ok = bool(result.get("ok", False))
            if not ok:
                logger.warning("Backend rejected %s: %s", action, result.get("error"))
            return ok
        except Exception:
            logger.exception("Backend failed on %s", action)
            return False

    async def read_telemetry(self) -> Optional[Dict[str, Any]]:
        try:
            v = self._vehicle()
            return v.telemetry()
        except Exception:
            return None

    def info(self) -> Dict[str, Any]:
        return {
            "kind": "simulator",
            "vehicle_id": self.vehicle_id,
        }

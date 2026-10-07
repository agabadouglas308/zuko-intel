"""
Mock fixed-wing backend.

Status vocabulary for a fixed-wing vehicle:
    idle, climbing, cruising, loitering, landing, landed
    (no "hovering" — fixed-wings cannot stop in the air)
"""

from typing import Any, Dict

from src.agent_runtime.backends.mock_base import MockBackendBase
from src.capability.profile import CapabilityProfile


class MockFixedWingBackend(MockBackendBase):
    def __init__(self, vehicle_id: str, profile: CapabilityProfile):
        super().__init__(vehicle_id, profile)
        self._position = {"x": 0.0, "y": 0.0, "z": 0.0}

    def _apply(self, action: str, params: Dict[str, Any]) -> None:
        if action == "takeoff":
            self._status = "climbing"
            self._position["z"] = float(params.get("altitude", 30.0))
        elif action == "navigate":
            self._status = "cruising"
            self._position["x"] = float(params.get("x", self._position["x"]))
            self._position["y"] = float(params.get("y", self._position["y"]))
            self._position["z"] = float(params.get("z", self._position["z"]))
        elif action == "loiter":
            self._status = "loitering"
            if "x" in params:
                self._position["x"] = float(params["x"])
            if "y" in params:
                self._position["y"] = float(params["y"])
        elif action == "rtl":
            self._status = "cruising"
        elif action == "land":
            self._status = "landed"
            self._position["z"] = 0.0
        elif action == "abort":
            self._status = "landing"

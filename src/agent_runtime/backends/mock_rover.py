"""
Mock ground rover backend.

Status vocabulary:
    idle, moving, stopped, returning
    (no altitude — ground only)
"""

from typing import Any, Dict

from src.agent_runtime.backends.mock_base import MockBackendBase
from src.capability.profile import CapabilityProfile


class MockRoverBackend(MockBackendBase):
    def _apply(self, action: str, params: Dict[str, Any]) -> None:
        if action == "navigate":
            self._status = "moving"
            self._position["x"] = float(params.get("x", self._position["x"]))
            self._position["y"] = float(params.get("y", self._position["y"]))
        elif action == "stop":
            self._status = "stopped"
        elif action == "rtl":
            self._status = "returning"
        elif action == "warn":
            self._status = "warning"
        elif action == "contain":
            self._status = "blocking"

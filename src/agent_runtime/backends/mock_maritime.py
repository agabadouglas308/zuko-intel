"""
Mock maritime (USV) backend.

Status vocabulary:
    idle, underway, holding, returning
"""

from typing import Any, Dict

from src.agent_runtime.backends.mock_base import MockBackendBase
from src.capability.profile import CapabilityProfile


class MockMaritimeBackend(MockBackendBase):
    def _apply(self, action: str, params: Dict[str, Any]) -> None:
        if action == "navigate":
            self._status = "underway"
            self._position["x"] = float(params.get("x", self._position["x"]))
            self._position["y"] = float(params.get("y", self._position["y"]))
        elif action == "stop":
            self._status = "holding"
        elif action == "rtl":
            self._status = "returning"
        elif action == "warn":
            self._status = "warning"

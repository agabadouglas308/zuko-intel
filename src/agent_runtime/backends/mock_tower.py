"""
Mock fixed sensor tower backend.

Status vocabulary:
    idle, observing, warning
    (cannot move at all)
"""

from typing import Any, Dict

from src.agent_runtime.backends.mock_base import MockBackendBase
from src.capability.profile import CapabilityProfile


class MockTowerBackend(MockBackendBase):
    def _apply(self, action: str, params: Dict[str, Any]) -> None:
        if action == "observe":
            self._status = "observing"
        elif action == "warn":
            self._status = "warning"

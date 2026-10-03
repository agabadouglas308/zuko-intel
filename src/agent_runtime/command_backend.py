"""
CommandBackend — the Flight Agent's interface to the flight controller.

The agent issues high-level commands (takeoff, navigate, hover, land,
rtl, abort). The backend translates them into MAVLink or whatever the
flight controller expects, and sends them over the transport.

Two implementations ship:
- SimulatorBackend: talks to the existing MAVLink bridge (UDP sim)
- MavlinkBackend: stub for a real Pixhawk (serial/CAN via transport)

Both share the same interface, so the agent does not change.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class CommandBackendError(Exception):
    pass


class CommandBackend(ABC):
    @abstractmethod
    async def send_command(self, action: str, params: Dict[str, Any]) -> bool:
        """
        Send a high-level command to the flight controller.

        Actions: takeoff, navigate, hover, land, rtl, abort
        Returns True if the command was accepted.
        """

    @abstractmethod
    async def read_telemetry(self) -> Optional[Dict[str, Any]]:
        """Return the latest telemetry snapshot, or None if unavailable."""

    @abstractmethod
    def info(self) -> Dict[str, Any]:
        """Introspection for the ground station."""

"""
CAN bus (UAVCAN / Cyphal) transport — the defence-grade link.

This is a stub. It defines the interface that a real implementation will
satisfy. CAN is the correct long-term choice because:
  - Differential signalling (twisted pair) is noise-immune.
  - Every frame carries a CRC and priority bits.
  - Multiple devices can share the bus (companion, payload, sensors).
  - Supported natively by Pixhawk 6X, Cube Orange, and most defence-grade
    flight controllers.

When hardware is available:
  - Use the `pycyphal` or `python-can` package.
  - Implement `UdpTransport`-style semantics over CAN frames.
  - Add arbitration ID layout for command vs. telemetry.
"""

from typing import Any, Dict, Optional

from src.agent_runtime.transports.base import (
    Transport,
    TransportNotImplementedError,
)


class CanTransport(Transport):
    kind = "can"

    def __init__(
        self,
        interface: str = "can0",
        bitrate: int = 1_000_000,
        node_id: int = 42,
    ):
        self.interface = interface
        self.bitrate = bitrate
        self.node_id = node_id
        self._connected = False

    async def open(self) -> None:
        raise TransportNotImplementedError(
            "CanTransport is a stub. Requires CAN-capable hardware "
            "(Pixhawk 6X or Cube Orange) and the pycyphal stack."
        )

    async def close(self) -> None:
        self._connected = False

    async def send(self, data: bytes) -> None:
        raise TransportNotImplementedError("CanTransport not implemented")

    async def receive(self, timeout: float = 0.5) -> Optional[bytes]:
        raise TransportNotImplementedError("CanTransport not implemented")

    def is_connected(self) -> bool:
        return False

    def info(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "interface": self.interface,
            "bitrate": self.bitrate,
            "node_id": self.node_id,
            "connected": False,
            "status": "stub",
            "note": "CAN/Cyphal is the recommended defence-grade transport.",
        }

"""
Serial (UART) transport — the current physical link to a Pixhawk.

This is a stub. It defines the interface that a real implementation will
satisfy once hardware is available. It is intentionally NOT a working
implementation so that we do not ship code that pretends to talk to a
Pixhawk when no Pixhawk exists.

When hardware is available:
  - Install pyserial (or pyserial-asyncio)
  - Replace the stub methods with real ones
  - Test against a bench Pixhawk with loopback first

Relevant critique: the defence review flagged UART as fragile in
high-EMI, high-vibration environments. The correct long-term link is
CAN (Cyphal). UART is still a valid first-prototype link.
"""

from typing import Any, Dict, Optional

from src.agent_runtime.transports.base import (
    Transport,
    TransportNotImplementedError,
)


class SerialTransport(Transport):
    kind = "serial"

    def __init__(
        self,
        device: str = "/dev/ttyACM0",
        baud: int = 57600,
        timeout: float = 0.5,
    ):
        self.device = device
        self.baud = baud
        self.timeout = timeout
        self._connected = False

    async def open(self) -> None:
        raise TransportNotImplementedError(
            "SerialTransport is a stub. Install hardware (Pixhawk + USB) "
            "and implement pyserial I/O before use."
        )

    async def close(self) -> None:
        self._connected = False

    async def send(self, data: bytes) -> None:
        raise TransportNotImplementedError("SerialTransport not implemented")

    async def receive(self, timeout: float = 0.5) -> Optional[bytes]:
        raise TransportNotImplementedError("SerialTransport not implemented")

    def is_connected(self) -> bool:
        return False

    def info(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "device": self.device,
            "baud": self.baud,
            "connected": False,
            "status": "stub",
            "note": "UART is fragile in high-EMI environments; plan CAN migration.",
        }

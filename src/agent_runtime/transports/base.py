"""
Transport abstraction for the ZukoIntel Flight Agent.

The Flight Agent must be able to speak to the flight controller over
different physical links without changing its logic. This module defines
the contract every transport must satisfy.

Design principles (from the defence review, Jan 2026):
  1. The transport is a leaf dependency. Higher layers never assume UDP,
     serial, or CAN.
  2. Every transport is async. Blocking I/O is forbidden in the hot path.
  3. Every transport is explicit about failures. Silent drops are bugs.
  4. Every transport exposes an introspection dict (info()) so the
     ground station can verify what link is actually in use.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class TransportError(Exception):
    """Raised for any transport-level failure."""


class TransportNotImplementedError(TransportError):
    """Raised by stub transports when the hardware is not yet present."""


class Transport(ABC):
    """
    Abstract transport interface.

    Lifecycle:
        t = SomeTransport(...)
        await t.open()
        await t.send(b'...')
        data = await t.receive(timeout=0.5)
        await t.close()
    """

    # Identity
    kind: str = "abstract"

    # ---- Lifecycle ----
    @abstractmethod
    async def open(self) -> None:
        """Establish the link. Raises TransportError on failure."""

    @abstractmethod
    async def close(self) -> None:
        """Release resources. Safe to call multiple times."""

    # ---- I/O ----
    @abstractmethod
    async def send(self, data: bytes) -> None:
        """Send a raw payload. Raises TransportError on failure."""

    @abstractmethod
    async def receive(self, timeout: float = 0.5) -> Optional[bytes]:
        """
        Read one payload. Returns None on timeout.
        Raises TransportError on unrecoverable failure.
        """

    # ---- Status ----
    @abstractmethod
    def is_connected(self) -> bool:
        """True if the link is usable right now."""

    @abstractmethod
    def info(self) -> Dict[str, Any]:
        """Introspection dict for the ground station dashboard."""

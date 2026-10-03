"""
Transport factory for the Flight Agent.

Usage:
    from src.agent_runtime.transports import make_transport
    t = make_transport("udp", remote_host="127.0.0.1", remote_port=14550)
    await t.open()
"""

from typing import Any, Dict

from src.agent_runtime.transports.base import (
    Transport,
    TransportError,
    TransportNotImplementedError,
)
from src.agent_runtime.transports.udp_transport import UdpTransport
from src.agent_runtime.transports.serial_transport import SerialTransport
from src.agent_runtime.transports.can_transport import CanTransport


_REGISTRY = {
    "udp": UdpTransport,
    "serial": SerialTransport,
    "can": CanTransport,
}


def make_transport(kind: str, **kwargs: Any) -> Transport:
    """Return a Transport instance for the given kind."""
    cls = _REGISTRY.get(kind.lower())
    if cls is None:
        raise TransportError(
            f"Unknown transport '{kind}'. "
            f"Available: {sorted(_REGISTRY.keys())}"
        )
    return cls(**kwargs)


def list_transports() -> Dict[str, str]:
    """Return {kind: status} for all registered transports."""
    status = {}
    for kind, cls in _REGISTRY.items():
        try:
            inst = cls()
            status[kind] = inst.info().get("status", "available")
        except Exception:
            status[kind] = "unavailable"
    return status


__all__ = [
    "Transport",
    "TransportError",
    "TransportNotImplementedError",
    "UdpTransport",
    "SerialTransport",
    "CanTransport",
    "make_transport",
    "list_transports",
]

"""Effector adapters.

Hardware adapters are disabled by default. The simulator adapter is the
only implementation shipped; real device integrations register here and
are gated by EFFECTOR_HARDWARE_ENABLED plus a per-device review.
"""
from src.effectors.base import (
    EffectorAdapter,
    SimulatedEffectorAdapter,
    get_adapter,
    HARDWARE_ENABLED,
)

__all__ = [
    "EffectorAdapter",
    "SimulatedEffectorAdapter",
    "get_adapter",
    "HARDWARE_ENABLED",
]

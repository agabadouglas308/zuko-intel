"""Effector adapter interface and the dry-run implementation."""
from __future__ import annotations

import os
from typing import Any, Dict, Optional


def _hardware_enabled() -> bool:
    return os.getenv("EFFECTOR_HARDWARE_ENABLED", "false").lower() in ("1", "true", "yes")


HARDWARE_ENABLED = _hardware_enabled()


class EffectorAdapter:
    """Contract a real device integration must implement.

    release() must be idempotent by release_id: a retry after a timeout
    must not fire twice. abort() must be safe to call at any time.
    """
    name = "base"
    simulated = True

    def release(self, release: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def abort(self, release_id: str) -> Dict[str, Any]:
        raise NotImplementedError


class SimulatedEffectorAdapter(EffectorAdapter):
    """Dry-run adapter: records the intent, emits nothing physical."""

    name = "simulated"
    simulated = True

    def release(self, release: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "simulated": True,
            "effector_id": release.get("effector_id"),
            "target": release.get("target"),
            "duration_s": release.get("duration_s", 0),
            "note": "dry-run: no physical output",
        }

    def abort(self, release_id: str) -> Dict[str, Any]:
        return {"simulated": True, "release_id": release_id, "note": "dry-run abort"}


# Hardware adapters register here after review, keyed by effector id.
_HARDWARE_ADAPTERS: Dict[str, EffectorAdapter] = {}


def register_hardware_adapter(effector_id: str, adapter: EffectorAdapter) -> None:
    _HARDWARE_ADAPTERS[effector_id] = adapter


def get_adapter(effector_id: str) -> EffectorAdapter:
    """Return a hardware adapter only when explicitly enabled and registered."""
    if HARDWARE_ENABLED:
        adapter: Optional[EffectorAdapter] = _HARDWARE_ADAPTERS.get(effector_id)
        if adapter is not None:
            return adapter
    return SimulatedEffectorAdapter()

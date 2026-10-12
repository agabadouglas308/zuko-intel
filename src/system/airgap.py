"""
Air-gap runtime state.

When AIRGAP_MODE is enabled, every service that would normally reach
the public internet must refuse to do so. The fallback path is always
explicit: cached data, a compiled default, or a documented no-op.

This module is the single source of truth. Services import it, never
read the env var directly.

Usage in a service:

    from src.system.airgap import airgap

    if airgap.enabled:
        logger.info("air-gap: weather fetch skipped, using fallback")
        return self._fallback()
    # ... normal fetch ...

The state is set once at startup from the environment, but can be
toggled at runtime for testing.
"""
import logging
import os
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

logger = logging.getLogger("system.airgap")


# ---------------------------------------------------------------------------
# Known external hosts that air-gap must block
# ---------------------------------------------------------------------------

EXTERNAL_HOSTS: Dict[str, str] = {
    "api.open-meteo.com":          "weather_service",
    "opensky-network.org":         "airspace_service",
    "davidmegginson.github.io":    "airspace_service",
    "api.groq.com":                "llm_advisor",
    "nominatim.openstreetmap.org": "geocoding",
    "tile.openstreetmap.org":      "map_tiles",
}


def host_is_external(host: str) -> Optional[str]:
    """
    Return the service name if the host is a known external dependency,
    else None.
    """
    if not host:
        return None
    h = host.lower()
    for known, service in EXTERNAL_HOSTS.items():
        if known in h:
            return service
    return None


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

@dataclass
class AirgapState:
    enabled: bool = False
    started_at: Optional[float] = None
    _services_blocked: Dict[str, int] = field(default_factory=dict)

    def __post_init__(self):
        self._lock = threading.Lock()

    def read_env(self) -> None:
        """Read AIRGAP_MODE from the environment. Called at startup."""
        raw = (os.getenv("AIRGAP_MODE") or "0").strip().lower()
        self.enabled = raw in ("1", "true", "yes", "on")
        self.started_at = time.time()
        logger.info("Air-gap mode: %s", "ENABLED" if self.enabled else "disabled")

    def record_block(self, service: str) -> None:
        """Called by a service when an external call is blocked."""
        with self._lock:
            self._services_blocked[service] = self._services_blocked.get(service, 0) + 1

    def blocked_counts(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._services_blocked)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "started_at": self.started_at,
            "uptime_s": round(time.time() - self.started_at, 1) if self.started_at else 0.0,
            "blocked": self.blocked_counts(),
            "external_hosts": EXTERNAL_HOSTS,
        }


# Module-level singleton
airgap = AirgapState()

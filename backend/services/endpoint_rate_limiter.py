"""
Per-user, per-category rate limiter.

Categories (each gets its own bucket):
  - missions: 20 requests / 60s
  - sandbox: 30 requests / 60s
  - agent: 10 requests / 60s
  - sim: 100 requests / 60s
  - default: 200 requests / 60s

Uses a token-bucket keyed by (username, category).
"""

import threading
import time
from typing import Dict, Tuple


class EndpointRateLimiter:
    # Per-user, per-category limits as (requests, window_seconds).
    # Read-heavy UI polling means limits need generous headroom.
    LIMITS = {
        "missions": (600, 60),      # ~10 req/s — comfortable for polling UI
        "sandbox": (60, 60),
        "agent": (30, 60),
        "sim": (600, 60),           # UI opens a WS + polls telemetry
        "default": (600, 60),
    }

    def __init__(self):
        # (username, category) -> (tokens, last_refill, capacity, refill_rate)
        self._buckets: Dict[Tuple[str, str], list] = {}
        self._lock = threading.Lock()

    def _category_for_path(self, path: str) -> str:
        if path.startswith("/missions"):
            return "missions"
        if path.startswith("/sandbox"):
            return "sandbox"
        if path.startswith("/agent") or path.startswith("/tool"):
            return "agent"
        if path.startswith("/sim"):
            return "sim"
        return "default"

    def check(self, username: str, path: str) -> Tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        category = self._category_for_path(path)
        capacity, window = self.LIMITS.get(category, self.LIMITS["default"])
        refill_rate = capacity / window

        key = (username, category)
        now = time.time()

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = [float(capacity), now, capacity, refill_rate]
                self._buckets[key] = bucket

            tokens, last_refill = bucket[0], bucket[1]
            elapsed = now - last_refill
            tokens = min(capacity, tokens + elapsed * refill_rate)
            bucket[0] = tokens
            bucket[1] = now

            if tokens >= 1.0:
                bucket[0] = tokens - 1.0
                return True, 0
            # Not enough tokens — compute retry-after
            retry_after = int((1.0 - tokens) / refill_rate) + 1
            return False, retry_after


endpoint_rate_limiter = EndpointRateLimiter()

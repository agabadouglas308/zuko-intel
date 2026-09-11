"""
Simple in-memory login rate limiter.

Tracks failed attempts per (username, client_ip) tuple.
After N failures within a rolling window, the key is locked out for M seconds.

This is per-process. If you later run multiple workers, move to Redis.
"""

import time
import threading
from typing import Dict, Tuple


class LoginRateLimiter:
    # Maximum failed attempts before lockout
    MAX_ATTEMPTS = 5
    # Rolling window in seconds (attempts older than this are forgotten)
    WINDOW_SECONDS = 300
    # Lockout duration in seconds
    LOCKOUT_SECONDS = 900

    def __init__(self):
        # key -> list of failure timestamps
        self._failures: Dict[str, list] = {}
        # key -> lockout expiry timestamp
        self._locked_until: Dict[str, float] = {}
        self._lock = threading.Lock()

    def _key(self, username: str, client_ip: str) -> str:
        return f"{username}:{client_ip}"

    def is_locked_out(self, username: str, client_ip: str) -> Tuple[bool, int]:
        """
        Returns (locked, seconds_remaining).
        """
        key = self._key(username, client_ip)
        with self._lock:
            now = time.time()
            if key in self._locked_until:
                remaining = self._locked_until[key] - now
                if remaining > 0:
                    return True, int(remaining)
                # lockout expired
                del self._locked_until[key]
                self._failures.pop(key, None)
            return False, 0

    def record_failure(self, username: str, client_ip: str):
        key = self._key(username, client_ip)
        with self._lock:
            now = time.time()
            failures = self._failures.setdefault(key, [])
            # Purge old attempts
            cutoff = now - self.WINDOW_SECONDS
            failures[:] = [t for t in failures if t > cutoff]
            failures.append(now)
            if len(failures) >= self.MAX_ATTEMPTS:
                self._locked_until[key] = now + self.LOCKOUT_SECONDS

    def record_success(self, username: str, client_ip: str):
        key = self._key(username, client_ip)
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)


login_limiter = LoginRateLimiter()

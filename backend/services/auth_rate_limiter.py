"""
Login rate limiter with persistent lockout state.

Tracks failed attempts per (username, client_ip). After MAX_ATTEMPTS
within WINDOW_SECONDS, the key is locked out for LOCKOUT_SECONDS.

State is held in memory for fast reads AND written through to the
`rate_limit_state` table so lockouts survive:
  - backend restarts
  - running multiple workers
  - operator interventions that would otherwise reset memory

If the DB is unavailable, the limiter falls back to memory-only mode
and logs once. Behaviour in that case is the pre-0.3 behaviour.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

logger = logging.getLogger("auth.rate_limiter")

_KIND = "login_lockout"


class LoginRateLimiter:
    MAX_ATTEMPTS = 5
    WINDOW_SECONDS = 300
    LOCKOUT_SECONDS = 900

    def __init__(self):
        self._failures: Dict[str, list] = {}
        self._locked_until: Dict[str, float] = {}
        self._lock = threading.Lock()
        self._db_enabled = True

    # ------------------------------------------------------------------
    # Public API (unchanged)
    # ------------------------------------------------------------------
    def _key(self, username: str, client_ip: str) -> str:
        return f"{username}:{client_ip}"

    def is_locked_out(self, username: str, client_ip: str) -> Tuple[bool, int]:
        key = self._key(username, client_ip)

        # 1. Memory fast path
        with self._lock:
            locked, remaining = self._check_memory(key)
        if locked:
            return True, remaining

        # 2. Cache miss — try DB
        with self._lock:
            has_state = key in self._failures or key in self._locked_until
        if not has_state and self._db_enabled:
            snap = self._db_load(key)
            if snap:
                with self._lock:
                    self._hydrate(key, snap)
                    return self._check_memory(key)

        return False, 0

    def record_failure(self, username: str, client_ip: str) -> None:
        key = self._key(username, client_ip)
        with self._lock:
            now = time.time()
            failures = self._failures.setdefault(key, [])
            cutoff = now - self.WINDOW_SECONDS
            failures[:] = [t for t in failures if t > cutoff]
            failures.append(now)
            if len(failures) >= self.MAX_ATTEMPTS:
                self._locked_until[key] = now + self.LOCKOUT_SECONDS
            snap = self._snapshot(key)
        self._db_save(key, snap)

    def record_success(self, username: str, client_ip: str) -> None:
        key = self._key(username, client_ip)
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)
        self._db_delete(key)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _check_memory(self, key: str) -> Tuple[bool, int]:
        now = time.time()
        if key in self._locked_until:
            remaining = self._locked_until[key] - now
            if remaining > 0:
                return True, int(remaining)
            del self._locked_until[key]
            self._failures.pop(key, None)
        return False, 0

    def _snapshot(self, key: str) -> dict:
        return {
            "failures": list(self._failures.get(key, [])),
            "locked_until": self._locked_until.get(key),
        }

    def _hydrate(self, key: str, snap: dict) -> None:
        self._failures[key] = list(snap.get("failures", []))
        if snap.get("locked_until"):
            self._locked_until[key] = float(snap["locked_until"])

    # ------------------------------------------------------------------
    # DB helpers — each opens a short-lived session, fails soft
    # ------------------------------------------------------------------
    def _db_load(self, key: str) -> Optional[dict]:
        try:
            from backend.database import SessionLocal
            from backend.models import RateLimitState
            db = SessionLocal()
            try:
                row = db.query(RateLimitState).filter(
                    RateLimitState.kind == _KIND,
                    RateLimitState.key == key,
                ).first()
                return dict(row.data or {}) if row else None
            finally:
                db.close()
        except Exception as e:
            self._db_enabled = False
            logger.warning(
                "login rate limiter: DB unavailable, memory-only mode (%s)",
                type(e).__name__,
            )
            return None

    def _db_save(self, key: str, snap: dict) -> None:
        if not self._db_enabled:
            return
        try:
            from backend.database import SessionLocal
            from backend.models import RateLimitState
            db = SessionLocal()
            try:
                row = db.query(RateLimitState).filter(
                    RateLimitState.kind == _KIND,
                    RateLimitState.key == key,
                ).first()

                locked_until = snap.get("locked_until")
                ttl_s = (
                    self.LOCKOUT_SECONDS + self.WINDOW_SECONDS
                    if locked_until
                    else self.WINDOW_SECONDS * 2
                )
                expires = datetime.now(timezone.utc) + timedelta(seconds=ttl_s)

                if row is None:
                    row = RateLimitState(
                        kind=_KIND, key=key, data=snap, expires_at=expires,
                    )
                    db.add(row)
                else:
                    row.data = snap
                    row.expires_at = expires
                db.commit()
            finally:
                db.close()
        except Exception as e:
            # Transient failure — do NOT flip _db_enabled off here.
            logger.debug("login rate limiter: DB save failed: %s", e)

    def _db_delete(self, key: str) -> None:
        if not self._db_enabled:
            return
        try:
            from backend.database import SessionLocal
            from backend.models import RateLimitState
            db = SessionLocal()
            try:
                db.query(RateLimitState).filter(
                    RateLimitState.kind == _KIND,
                    RateLimitState.key == key,
                ).delete()
                db.commit()
            finally:
                db.close()
        except Exception as e:
            logger.debug("login rate limiter: DB delete failed: %s", e)

    # ------------------------------------------------------------------
    # Test / operator helper
    # ------------------------------------------------------------------
    def reset_all(self) -> None:
        """Clear all in-memory AND DB state for this limiter."""
        with self._lock:
            self._failures.clear()
            self._locked_until.clear()
        try:
            from backend.database import SessionLocal
            from backend.models import RateLimitState
            db = SessionLocal()
            try:
                db.query(RateLimitState).filter(
                    RateLimitState.kind == _KIND,
                ).delete()
                db.commit()
            finally:
                db.close()
        except Exception:
            pass


login_limiter = LoginRateLimiter()

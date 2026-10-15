"""
Per-user, per-category token-bucket rate limiter.

State is memory-first for speed (this check runs on every request).
Every ~10 seconds a background task flushes the in-memory state to the
`rate_limit_state` table, and state is loaded from DB at startup.

The state is approximate across multiple workers: two workers flushing
at the same time may each believe they have more tokens than they do.
For strict global limits, use Redis or run a single worker.
"""

import asyncio
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

logger = logging.getLogger("endpoint.rate_limiter")

_KIND = "endpoint_bucket"
_FLUSH_INTERVAL_S = 10.0


class EndpointRateLimiter:
    LIMITS = {
        "missions": (600, 60),
        "sandbox": (60, 60),
        "agent": (30, 60),
        "sim": (600, 60),
        "default": (600, 60),
    }

    def __init__(self):
        self._buckets: Dict[Tuple[str, str], list] = {}
        self._lock = threading.Lock()
        self._flush_task: Optional[asyncio.Task] = None
        self._running = False

    # ------------------------------------------------------------------
    # Public API (unchanged)
    # ------------------------------------------------------------------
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

            retry_after = int((1.0 - tokens) / refill_rate) + 1
            return False, retry_after

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    async def load_from_db(self) -> int:
        """Load persisted buckets from DB into memory. Called at startup."""
        try:
            from backend.database import SessionLocal
            from backend.models import RateLimitState
            loop = asyncio.get_running_loop()

            def _load():
                db = SessionLocal()
                try:
                    rows = db.query(RateLimitState).filter(
                        RateLimitState.kind == _KIND,
                    ).all()
                    return [(r.key, dict(r.data or {})) for r in rows]
                finally:
                    db.close()

            rows = await loop.run_in_executor(None, _load)
            now = time.time()
            loaded = 0
            with self._lock:
                for key_str, data in rows:
                    if "|" not in key_str:
                        continue
                    username, category = key_str.split("|", 1)
                    capacity, window = self.LIMITS.get(
                        category, self.LIMITS["default"]
                    )
                    refill_rate = capacity / window
                    tokens = float(data.get("tokens", capacity))
                    last_refill = float(data.get("last_refill", now))
                    self._buckets[(username, category)] = [
                        tokens, last_refill, capacity, refill_rate,
                    ]
                    loaded += 1
            if loaded:
                logger.info(
                    "endpoint rate limiter: loaded %d buckets from DB", loaded,
                )
            return loaded
        except Exception as e:
            logger.warning(
                "endpoint rate limiter: could not load from DB: %s", e,
            )
            return 0

    async def start_flush_loop(self) -> None:
        if self._running:
            return
        self._running = True
        self._flush_task = asyncio.create_task(self._flush_loop())
        logger.info("endpoint rate limiter: flush loop started")

    async def stop_flush_loop(self) -> None:
        self._running = False
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
            self._flush_task = None

    async def _flush_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(_FLUSH_INTERVAL_S)
                await self._flush_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("endpoint rate limiter: flush failed")

    async def _flush_once(self) -> None:
        with self._lock:
            snapshot = {
                f"{u}|{c}": {"tokens": b[0], "last_refill": b[1]}
                for (u, c), b in self._buckets.items()
            }
        if not snapshot:
            return

        try:
            from backend.database import SessionLocal
            from backend.models import RateLimitState
            loop = asyncio.get_running_loop()

            def _write():
                db = SessionLocal()
                try:
                    now = datetime.now(timezone.utc)
                    expires = now + timedelta(seconds=3600)
                    for key_str, data in snapshot.items():
                        row = db.query(RateLimitState).filter(
                            RateLimitState.kind == _KIND,
                            RateLimitState.key == key_str,
                        ).first()
                        if row is None:
                            row = RateLimitState(
                                kind=_KIND, key=key_str,
                                data=data, expires_at=expires,
                            )
                            db.add(row)
                        else:
                            row.data = data
                            row.expires_at = expires
                    db.query(RateLimitState).filter(
                        RateLimitState.expires_at < now,
                    ).delete()
                    db.commit()
                finally:
                    db.close()

            await loop.run_in_executor(None, _write)
        except Exception as e:
            logger.debug("endpoint rate limiter: flush failed: %s", e)

    def reset_all(self) -> None:
        with self._lock:
            self._buckets.clear()


endpoint_rate_limiter = EndpointRateLimiter()

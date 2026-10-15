"""
Database health watchdog.

When Postgres is unavailable, background services used to spam full
tracebacks every few seconds. This module centralises the "is the DB
up?" question so each service can fail-soft and the operator sees
ONE warning per outage, one "back online" line on recovery.
"""

import logging
import time

from sqlalchemy.exc import OperationalError

logger = logging.getLogger("db.watchdog")

# How long the background loops wait between attempts while DB is down.
DB_DOWN_BACKOFF_SECONDS = 30.0

# Minimum interval between repeated "DB unavailable" warnings.
WARNING_COOLDOWN_S = 60.0


def _short(msg: str, limit: int = 160) -> str:
    msg = " ".join(msg.split())
    return msg if len(msg) <= limit else msg[: limit - 1] + "\u2026"


class DBWatchdog:
    def __init__(self, cooldown_s: float = WARNING_COOLDOWN_S):
        self._available: bool = True
        self._cooldown_s: float = cooldown_s
        self._last_warning_ts: float = 0.0
        self._consecutive_failures: int = 0

    @property
    def available(self) -> bool:
        return self._available

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    def note_success(self) -> None:
        if not self._available:
            logger.info(
                "Database is back online (after %d failed probe(s))",
                self._consecutive_failures,
            )
        self._available = True
        self._consecutive_failures = 0

    def note_failure(self, exc: BaseException) -> None:
        was_available = self._available
        self._available = False
        self._consecutive_failures += 1
        now = time.time()
        if was_available or (now - self._last_warning_ts) > self._cooldown_s:
            logger.warning(
                "Database unavailable (probe #%d): %s",
                self._consecutive_failures, _short(str(exc)),
            )
            self._last_warning_ts = now

    @staticmethod
    def is_db_error(exc: BaseException) -> bool:
        return isinstance(exc, OperationalError)


db_watchdog = DBWatchdog()

"""
C2Dispatcher — routes C2Events to one or more connectors, with a bounded
retry buffer.

Design:
    - Holds a list of connectors (usually one, sometimes two: e.g. HTTP
      to the ministry's C2 AND File for local audit).
    - push(events): attempts delivery to all connectors.
    - If ANY connector fails, the batch stays in the buffer for the next
      flush. Successful connectors may therefore see events twice — that
      is deliberate (at-least-once delivery, which is what a C2 system
      expects for alerting).
    - The buffer is bounded; oldest events drop first.

The dispatcher is safe to call from sync code paths via dispatch_async()
which schedules a task on the running loop, or is a no-op when no loop
is running.
"""
import asyncio
import logging
from typing import List, Optional

from src.c2.connector import C2Connector, NullConnector
from src.c2.event import C2Event

logger = logging.getLogger("c2.dispatcher")


class C2Dispatcher:
    def __init__(self, capacity: int = 1000):
        self._connectors: List[C2Connector] = []
        self._buffer: List[C2Event] = []
        self._capacity = capacity
        self._lock: Optional[asyncio.Lock] = None

    # ------------------------------------------------------------------
    # Connector management
    # ------------------------------------------------------------------
    def set_connector(self, connector: C2Connector) -> None:
        """Replace the active connector set with a single one."""
        self._connectors = [connector]

    def add_connector(self, connector: C2Connector) -> None:
        self._connectors.append(connector)

    def clear_connectors(self) -> None:
        self._connectors.clear()

    def connectors(self) -> List[C2Connector]:
        return list(self._connectors)

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    @property
    def pending(self) -> int:
        return len(self._buffer)

    def stats(self) -> dict:
        return {
            "connectors": [c.info() for c in self._connectors],
            "pending": len(self._buffer),
            "capacity": self._capacity,
        }

    # ------------------------------------------------------------------
    # Delivery
    # ------------------------------------------------------------------
    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def dispatch(self, event: C2Event) -> None:
        await self._send([event])

    async def dispatch_many(self, events: List[C2Event]) -> None:
        await self._send(events)

    async def flush(self) -> int:
        """Try to deliver whatever is buffered. Returns count delivered (or 0)."""
        if not self._buffer:
            return 0
        async with self._get_lock():
            batch = self._buffer
            self._buffer = []
        delivered = await self._deliver(batch)
        if not delivered:
            self._buffer = (batch + self._buffer)[-self._capacity:]
            return 0
        return len(batch)

    def dispatch_async(self, event: C2Event) -> None:
        """
        Fire-and-forget from a sync context (e.g. the MCE's _log_event).
        No-op if there's no running event loop.
        """
        if not self._connectors:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._send([event]))
        except RuntimeError:
            # No running loop — skip silently. Events still land in the DB.
            pass

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    async def _send(self, events: List[C2Event]) -> None:
        if not self._connectors:
            return
        async with self._get_lock():
            # Prepend any buffered events so we deliver in order
            all_batch = self._buffer + list(events)
            self._buffer = []
        ok = await self._deliver(all_batch)
        if not ok:
            # Retain for retry, bounded
            self._buffer = all_batch[-self._capacity:]

    async def _deliver(self, batch: List[C2Event]) -> bool:
        if not batch or not self._connectors:
            return True
        all_ok = True
        for c in self._connectors:
            try:
                ok = await c.push(batch)
                if not ok:
                    all_ok = False
            except Exception:
                logger.exception("C2 connector %s raised", c.name)
                all_ok = False
        return all_ok


# Module-level singleton — MCE uses this directly.
c2_dispatcher = C2Dispatcher()

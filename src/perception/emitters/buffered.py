"""
BufferedEmitter — wraps an inner emitter with a local buffer that
holds events when the link is down.

Model:
    link up  : events forward to the inner emitter immediately
    link down: events accumulate in a bounded deque
    on link transition down->up: the queue flushes to the inner emitter

Every buffered event is stamped with `observed_at` (wall time at the
vehicle when the detection was made) so the ground station can see
when it actually happened, not when the link came back.

This is the on-vehicle half of edge perception. The other half —
running the detector locally — is already done; the perception
pipeline has always run wherever it's deployed.
"""
import logging
import time
from collections import deque
from typing import Any, Dict, Optional

from src.perception.emitters.base import Emitter

logger = logging.getLogger("perception.emitter.buffered")


class BufferedEmitter(Emitter):
    def __init__(
        self,
        inner: Emitter,
        capacity: int = 5000,
        link_up: bool = True,
    ):
        self.inner = inner
        self.capacity = capacity
        self._buffer: deque = deque(maxlen=capacity)
        self._link_up = link_up
        self._dropped = 0
        self._forwarded = 0
        self._buffered_total = 0

    # ------------------------------------------------------------------
    # Link control
    # ------------------------------------------------------------------
    def set_link(self, up: bool) -> None:
        """Toggle link state. Flushes on down -> up transition."""
        was_up = self._link_up
        self._link_up = up
        if not was_up and up:
            self.flush()
        elif was_up and not up:
            logger.info("Link down — buffering begins (capacity=%d)", self.capacity)

    @property
    def link_up(self) -> bool:
        return self._link_up

    @property
    def pending(self) -> int:
        return len(self._buffer)

    @property
    def stats(self) -> Dict[str, int]:
        return {
            "forwarded": self._forwarded,
            "buffered_total": self._buffered_total,
            "dropped": self._dropped,
            "pending": len(self._buffer),
        }

    # ------------------------------------------------------------------
    # Emitter API
    # ------------------------------------------------------------------
    def emit(self, event: Dict[str, Any]) -> bool:
        # Stamp the observation time so the ground station sees when
        # this actually happened.
        if "observed_at" not in event:
            event = {**event, "observed_at": time.time()}

        if self._link_up:
            ok = self.inner.emit(event)
            if ok:
                self._forwarded += 1
            return ok

        # Link down — buffer
        before = len(self._buffer)
        self._buffer.append(event)
        self._buffered_total += 1
        if before == self.capacity:
            # deque silently dropped the oldest
            self._dropped += 1
        return True   # accepted for delivery, not yet delivered

    def flush(self) -> int:
        """
        Send everything in the buffer. Returns the number of events
        successfully delivered.
        """
        if not self._buffer:
            return 0

        logger.info("Link up — flushing %d buffered events", len(self._buffer))
        delivered = 0
        # Drain oldest-first so the ground station sees events in order
        while self._buffer:
            ev = self._buffer.popleft()
            if self.inner.emit(ev):
                delivered += 1
                self._forwarded += 1
            else:
                # Re-queue this event and stop; will retry on next flush
                self._buffer.appendleft(ev)
                logger.warning("Flush aborted after %d deliveries", delivered)
                break
        return delivered

    def close(self) -> None:
        # Best-effort: try one last flush
        try:
            self.flush()
        except Exception:
            pass
        self.inner.close()

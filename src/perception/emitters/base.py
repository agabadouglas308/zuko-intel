"""
Emitter — abstract sink for PerceptionEvent payloads.

An emitter takes a plain dict matching the /perception/events request
body and delivers it somewhere: over HTTP to the running backend, into
the PerceptionService in-process, or to a JSONL file for offline work.

Emitters never raise for network errors. They log and return False, so
the pipeline keeps running when the backend is down.
"""
from abc import ABC, abstractmethod
from typing import Any, Dict


class Emitter(ABC):
    @abstractmethod
    def emit(self, event: Dict[str, Any]) -> bool:
        """Deliver one event. Return True on success."""

    def close(self) -> None:
        """Release resources. Idempotent."""

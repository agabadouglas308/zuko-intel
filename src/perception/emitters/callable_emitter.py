"""
CallableEmitter — wraps any callable that accepts an event dict.

Useful for tests and for embedding the pipeline inside another process
without HTTP overhead:

    collected = []
    emitter = CallableEmitter(collected.append)
    ...
    assert len(collected) == 3
"""
from typing import Any, Callable, Dict

from src.perception.emitters.base import Emitter


class CallableEmitter(Emitter):
    def __init__(self, fn: Callable[[Dict[str, Any]], Any]):
        self.fn = fn
        self.count = 0

    def emit(self, event: Dict[str, Any]) -> bool:
        try:
            self.fn(event)
            self.count += 1
            return True
        except Exception:
            return False

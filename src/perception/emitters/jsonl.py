"""
JsonlEmitter — appends each event as one JSON line to a file.

Useful for:
  - Offline demos without a running backend
  - Recording a stream for later replay
  - Debugging exactly what the pipeline produces

The file is opened in append mode and flushed after every line, so
partial streams survive a crash.
"""
import json
import logging
import os
from typing import Any, Dict, Optional, TextIO

from src.perception.emitters.base import Emitter

logger = logging.getLogger("perception.emitter.jsonl")


class JsonlEmitter(Emitter):
    def __init__(self, path: str = "logs/perception.jsonl"):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._fp: Optional[TextIO] = None

    def _ensure_fp(self) -> TextIO:
        if self._fp is None:
            self._fp = open(self.path, "a", encoding="utf-8")
        return self._fp

    def emit(self, event: Dict[str, Any]) -> bool:
        try:
            fp = self._ensure_fp()
            fp.write(json.dumps(event, default=str) + "\n")
            fp.flush()
            return True
        except OSError as e:
            logger.warning("JSONL emit failed: %s", e)
            return False

    def close(self) -> None:
        if self._fp is not None:
            self._fp.close()
            self._fp = None

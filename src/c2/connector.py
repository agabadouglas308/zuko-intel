"""
C2Connector — abstract interface for pushing C2Events to an external
command-and-control system.

Three implementations ship:

    NullConnector  no-op (default — safe for local dev and CI)
    FileConnector  appends JSONL (works offline, useful for air-gap audit)
    HttpConnector  POSTs to an external C2 webhook

Each implementation is best-effort. Failures never block the MCE; the
dispatcher retains the batch for retry.
"""
import json
import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from src.c2.event import C2Event

logger = logging.getLogger("c2.connector")


class C2Connector(ABC):
    name: str = "abstract"

    @abstractmethod
    async def push(self, events: List[C2Event]) -> bool:
        """Deliver a batch. Return True on success."""

    async def close(self) -> None:
        """Release resources. Idempotent."""

    def info(self) -> Dict[str, Any]:
        return {"name": self.name}


# ---------------------------------------------------------------------------
# NullConnector
# ---------------------------------------------------------------------------

class NullConnector(C2Connector):
    """Accepts everything, does nothing. Default for local + CI."""
    name = "null"

    async def push(self, events: List[C2Event]) -> bool:
        return True


# ---------------------------------------------------------------------------
# FileConnector
# ---------------------------------------------------------------------------

class FileConnector(C2Connector):
    """
    Append every event as one JSON line. Suitable for:
      - air-gapped deployments where a tape / audit export is the C2 link
      - audit trails independent of the DB
      - test inspection
    """
    name = "file"

    def __init__(self, path: str = "logs/c2_events.jsonl"):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    async def push(self, events: List[C2Event]) -> bool:
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                for ev in events:
                    f.write(json.dumps(ev.to_dict(), default=str) + "\n")
            return True
        except OSError:
            logger.exception("FileConnector write failed")
            return False

    def info(self) -> Dict[str, Any]:
        return {"name": self.name, "path": self.path}


# ---------------------------------------------------------------------------
# HttpConnector
# ---------------------------------------------------------------------------

class HttpConnector(C2Connector):
    """
    POST a JSON body {"events": [...]} to an external URL.

    Wire format is deliberately simple: a single POST per batch, JSON in,
    status code out. Any real C2 adapter (Blue UAS, STANAG, custom)
    implements the same shape on their side.
    """
    name = "http"

    def __init__(
        self,
        url: str,
        token: Optional[str] = None,
        timeout: float = 5.0,
    ):
        if not url:
            raise ValueError("HttpConnector requires a URL")
        self.url = url
        self.token = token
        self.timeout = timeout

    async def push(self, events: List[C2Event]) -> bool:
        import httpx
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        body = {"events": [e.to_dict() for e in events]}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.post(self.url, json=body, headers=headers)
                if r.status_code >= 400:
                    logger.warning("C2 HTTP push rejected: %s %s", r.status_code, r.text[:200])
                    return False
                return True
        except Exception:
            logger.warning("C2 HTTP push failed")
            return False

    def info(self) -> Dict[str, Any]:
        return {"name": self.name, "url": self.url}

"""
HttpEmitter — POSTs events to /perception/events on the running backend.

Requires a valid JWT. If the backend is unreachable or returns an
error, logs and returns False. The pipeline keeps running.
"""
import logging
from typing import Any, Dict, Optional

import httpx

from src.perception.emitters.base import Emitter

logger = logging.getLogger("perception.emitter.http")


class HttpEmitter(Emitter):
    def __init__(
        self,
        api_base: str = "http://localhost:8001",
        token: Optional[str] = None,
        timeout: float = 5.0,
        raise_on_error: bool = False,
    ):
        if not token:
            raise ValueError(
                "HttpEmitter requires a token. Get one via POST /auth/login "
                "or set ZUKO_API_TOKEN in the environment."
            )
        self.api_base = api_base.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.raise_on_error = raise_on_error
        self._client: Optional[httpx.Client] = None

    def _ensure_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=self.timeout,
                headers={"Authorization": f"Bearer {self.token}"},
            )
        return self._client

    def emit(self, event: Dict[str, Any]) -> bool:
        url = f"{self.api_base}/perception/events"
        try:
            r = self._ensure_client().post(url, json=event)
            if r.status_code >= 400:
                logger.warning(
                    "HTTP emit rejected (%s): %s", r.status_code, r.text[:200]
                )
                if self.raise_on_error:
                    raise RuntimeError(f"Emit failed: {r.status_code} {r.text}")
                return False
            return True
        except httpx.HTTPError as e:
            logger.warning("HTTP emit failed: %s", e)
            if self.raise_on_error:
                raise
            return False

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

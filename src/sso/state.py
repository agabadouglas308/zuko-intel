"""
SSOStateStore — in-memory state/nonce tracking for the OIDC flow.

The OIDC spec requires the client to send a `state` parameter that the
IdP echoes back. The server must verify it matches an outstanding
login attempt to prevent CSRF and replay.

Structure:
    state -> {nonce, config_id, created_at}
Entries expire after STATE_TTL_S (default 10 minutes) and are
consumed on use.

Single-process only. For a multi-worker deployment, swap this for
Redis. The interface is dict-shaped, so the swap is a two-line change.
"""
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Dict, Optional, Tuple


STATE_TTL_S = 600.0


@dataclass
class PendingLogin:
    state: str
    nonce: str
    config_id: str
    created_at: float


class SSOStateStore:
    def __init__(self, ttl_s: float = STATE_TTL_S):
        self._store: Dict[str, PendingLogin] = {}
        self._lock = threading.Lock()
        self._ttl_s = ttl_s

    def create(self, config_id: str) -> PendingLogin:
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        entry = PendingLogin(
            state=state, nonce=nonce, config_id=config_id, created_at=time.time(),
        )
        with self._lock:
            self._purge_locked()
            self._store[state] = entry
        return entry

    def consume(self, state: str) -> Optional[PendingLogin]:
        """
        Return the pending login for `state`, removing it. Returns None
        if unknown or expired.
        """
        with self._lock:
            self._purge_locked()
            entry = self._store.pop(state, None)
        if entry is None:
            return None
        if (time.time() - entry.created_at) > self._ttl_s:
            return None
        return entry

    def _purge_locked(self) -> None:
        now = time.time()
        expired = [
            s for s, e in self._store.items()
            if (now - e.created_at) > self._ttl_s
        ]
        for s in expired:
            self._store.pop(s, None)

    def size(self) -> int:
        with self._lock:
            return len(self._store)


state_store = SSOStateStore()


# ---------------------------------------------------------------------------
# Package export
# ---------------------------------------------------------------------------

"""
Short-lived, single-use WebSocket tickets.

Flow:
  1. Authenticated client calls POST /auth/ws-ticket with their JWT.
  2. Server returns an opaque ticket (uuid4 hex), valid for 30s, single use.
  3. Client connects to the WebSocket with ?ticket=<opaque>.
  4. Server consumes the ticket atomically (deletes it) and checks expiry.
     On success, the WS connection is authorised for the bound username.
"""

import secrets
import threading
import time
from typing import Dict, Optional, Tuple


class WSTicketService:
    TICKET_TTL_SECONDS = 30

    def __init__(self):
        # ticket -> (username, expires_at)
        self._tickets: Dict[str, Tuple[str, float]] = {}
        self._lock = threading.Lock()

    def issue(self, username: str) -> Tuple[str, int]:
        """Create a ticket for the given username. Returns (ticket, ttl)."""
        ticket = secrets.token_urlsafe(24)
        expires_at = time.time() + self.TICKET_TTL_SECONDS
        with self._lock:
            self._purge_expired_locked()
            self._tickets[ticket] = (username, expires_at)
        return ticket, self.TICKET_TTL_SECONDS

    def consume(self, ticket: str) -> Optional[str]:
        """Validate and consume a ticket. Returns username or None."""
        with self._lock:
            self._purge_expired_locked()
            entry = self._tickets.pop(ticket, None)
            if not entry:
                return None
            username, expires_at = entry
            if time.time() > expires_at:
                return None
            return username

    def _purge_expired_locked(self):
        now = time.time()
        expired = [k for k, (_, exp) in self._tickets.items() if exp < now]
        for k in expired:
            self._tickets.pop(k, None)


ws_ticket_service = WSTicketService()

"""
Time helpers.

Rationale: Python 3.12 deprecated utcnow(). It still works but
emits a DeprecationWarning and is scheduled for removal. The stdlib's
recommended replacement (datetime.now(timezone.utc)) returns an *aware*
datetime, which changes comparison semantics with the naive datetimes
stored in the DB.

utcnow() returns a *naive* datetime representing UTC, matching the old
behaviour byte-for-byte. The deprecation warning is gone, and every
existing comparison and DB round-trip is unchanged.
"""
from datetime import datetime, timezone

__all__ = ["utcnow"]

def utcnow() -> datetime:
    """Current time as a naive UTC datetime."""
    return datetime.now(timezone.utc).replace(tzinfo=None)

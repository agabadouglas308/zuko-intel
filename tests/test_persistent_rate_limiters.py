"""Tests for persistent rate limiters (Tier 0.3)."""
import time

import pytest


# ---------------------------------------------------------------------------
# Login limiter
# ---------------------------------------------------------------------------

def test_login_lockout_written_to_db(db_session):
    from backend.services.auth_rate_limiter import login_limiter
    from backend.models import RateLimitState

    login_limiter.reset_all()

    for _ in range(5):
        login_limiter.record_failure("alice", "1.2.3.4")

    row = db_session.query(RateLimitState).filter(
        RateLimitState.kind == "login_lockout",
    ).first()
    assert row is not None
    assert row.data["locked_until"] is not None


def test_login_lockout_survives_restart(db_session):
    """Simulate a process restart by clearing memory, keeping DB."""
    from backend.services.auth_rate_limiter import login_limiter

    login_limiter.reset_all()

    for _ in range(5):
        login_limiter.record_failure("bob", "5.6.7.8")

    locked, _ = login_limiter.is_locked_out("bob", "5.6.7.8")
    assert locked

    # Clear memory ONLY (not DB) — simulates a fresh process
    login_limiter._failures.clear()
    login_limiter._locked_until.clear()

    # Should re-hydrate from DB
    locked, remaining = login_limiter.is_locked_out("bob", "5.6.7.8")
    assert locked
    assert remaining > 0

    login_limiter.reset_all()


def test_login_success_clears_both_memory_and_db(db_session):
    from backend.services.auth_rate_limiter import login_limiter
    from backend.models import RateLimitState

    login_limiter.reset_all()

    for _ in range(3):
        login_limiter.record_failure("carol", "9.9.9.9")

    login_limiter.record_success("carol", "9.9.9.9")

    # Memory is empty
    locked, _ = login_limiter.is_locked_out("carol", "9.9.9.9")
    assert not locked

    # DB has no rows for this key
    row = db_session.query(RateLimitState).filter(
        RateLimitState.kind == "login_lockout",
        RateLimitState.key == "carol:9.9.9.9",
    ).first()
    assert row is None


def test_login_below_threshold_not_locked(db_session):
    from backend.services.auth_rate_limiter import login_limiter

    login_limiter.reset_all()
    for _ in range(4):
        login_limiter.record_failure("dan", "1.1.1.1")

    locked, _ = login_limiter.is_locked_out("dan", "1.1.1.1")
    assert not locked
    login_limiter.reset_all()


# ---------------------------------------------------------------------------
# Endpoint limiter
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_endpoint_buckets_load_from_db(db_session):
    from backend.services.endpoint_rate_limiter import endpoint_rate_limiter

    endpoint_rate_limiter.reset_all()

    # Consume a few tokens
    for _ in range(3):
        endpoint_rate_limiter.check("eve", "/missions")

    # Force a flush to DB
    await endpoint_rate_limiter._flush_once()

    # Clear memory
    endpoint_rate_limiter.reset_all()

    # Reload from DB
    n = await endpoint_rate_limiter.load_from_db()
    assert n >= 1

    endpoint_rate_limiter.reset_all()


@pytest.mark.asyncio
async def test_endpoint_flush_writes_rows(db_session):
    from backend.services.endpoint_rate_limiter import endpoint_rate_limiter
    from backend.models import RateLimitState

    endpoint_rate_limiter.reset_all()

    endpoint_rate_limiter.check("frank", "/sim")
    await endpoint_rate_limiter._flush_once()

    row = db_session.query(RateLimitState).filter(
        RateLimitState.kind == "endpoint_bucket",
        RateLimitState.key == "frank|sim",
    ).first()
    assert row is not None
    assert "tokens" in row.data

    endpoint_rate_limiter.reset_all()


def test_endpoint_check_still_works_in_memory():
    """The hot path is memory-only; this must not require DB."""
    from backend.services.endpoint_rate_limiter import endpoint_rate_limiter

    endpoint_rate_limiter.reset_all()

    # Fresh bucket starts with full capacity
    for _ in range(100):
        allowed, _ = endpoint_rate_limiter.check("grace", "/missions")
        assert allowed

    # Hammer to exhaust (600/min default)
    for _ in range(600):
        allowed, retry = endpoint_rate_limiter.check("grace", "/missions")
    allowed, retry = endpoint_rate_limiter.check("grace", "/missions")
    assert not allowed
    assert retry > 0

"""
Proves that caller-supplied context drives threat classification
through the full /perception/events -> UnderstandingService path.
"""
import uuid
import pytest

pytestmark = pytest.mark.asyncio


async def _ingest(client, headers, **overrides):
    payload = {
        "sensor_id": f"cam-{uuid.uuid4().hex[:6]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
    }
    payload.update(overrides)
    r = await client.post("/perception/events", json=payload, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Baseline: no context → benign/unknown
# ---------------------------------------------------------------------------

async def test_no_context_is_low_threat(client, admin_headers):
    body = await _ingest(client, admin_headers)
    # drone (0.25) + high_conf (0.10) = 0.35 → "unknown"
    assert body["threat_level"] in ("benign", "unknown"), body
    assert body["details"]["assessment_context"] == {}


# ---------------------------------------------------------------------------
# Night + restricted zone flips it
# ---------------------------------------------------------------------------

async def test_night_restricted_drone_is_hostile(client, admin_headers):
    body = await _ingest(
        client, admin_headers,
        context={
            "is_daylight": False,
            "site_zone": "restricted",
            "repeat_offender": True,
        },
    )
    # 0.35 + 0.15 (night) + 0.30 (restricted) + 0.20 (repeat) = 1.00 → hostile
    assert body["threat_level"] == "hostile", body
    assert body["threat_score"] == 1.0
    assert body["details"]["assessment_context"]["site_zone"] == "restricted"


async def test_perimeter_zone_alone_is_suspicious(client, admin_headers):
    body = await _ingest(
        client, admin_headers,
        context={"site_zone": "perimeter", "is_daylight": False},
    )
    # 0.35 + 0.15 + 0.15 = 0.65 → suspicious
    assert body["threat_level"] == "suspicious", body


async def test_fast_approach_bonus_applies(client, admin_headers):
    body = await _ingest(
        client, admin_headers,
        speed_mps=25.0,
        context={"baseline_speed_mps": 8.0},
    )
    # 0.35 + 0.15 (fast) = 0.50 → suspicious
    assert body["threat_level"] == "suspicious", body


async def test_context_is_preserved_verbatim(client, admin_headers):
    ctx = {
        "is_daylight": True,
        "site_zone": "public",
        "baseline_speed_mps": 3.0,
        "known_patrol": True,
    }
    body = await _ingest(client, admin_headers, context=ctx)
    stored = body["details"]["assessment_context"]
    assert stored == ctx


async def test_known_patrol_reduces_score(client, admin_headers):
    """known_patrol bonus is -0.25, and should dampen."""
    body = await _ingest(
        client, admin_headers,
        object_class="person",
        confidence=0.9,
        context={"known_patrol": True},
    )
    # person (0.10) + high_conf (0.10) - known_patrol (0.25) = -0.05 → benign
    assert body["threat_level"] == "benign", body


async def test_ingest_requires_auth(client):
    r = await client.post("/perception/events", json={
        "sensor_id": "x", "sensor_type": "camera",
        "object_class": "drone", "confidence": 0.9,
        "context": {"site_zone": "restricted"},
    })
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Regression: watcher re-assessment must not downgrade events
# ---------------------------------------------------------------------------

async def test_reassessment_preserves_context(client, admin_headers):
    """
    Proves the bug we just fixed: when /reactive/propose re-runs
    understanding, it must reuse the stored context, not a blank one.

    Before the fix, this test would fail — the event would be
    downgraded from suspicious to benign during propose().
    """
    import uuid
    import httpx

    # Create a vehicle for the proposer
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"proposer_test_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    vid = r.json()["vehicle_id"]

    # Ingest with hostile-triggering context
    payload = {
        "sensor_id": f"cam-{uuid.uuid4().hex[:6]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        # A response mission needs a position fix; without one the
        # proposer now refuses rather than guessing the origin.
        "local_x": 5.0,
        "local_y": 5.0,
        "local_z": 20.0,
        "context": {
            "is_daylight": False,
            "site_zone": "restricted",
            "repeat_offender": True,
        },
    }
    r = await client.post("/perception/events", json=payload, headers=admin_headers)
    assert r.status_code == 200
    ev = r.json()
    assert ev["threat_level"] in ("suspicious", "hostile"), ev
    original_level = ev["threat_level"]
    original_score = ev["threat_score"]

    # Now call /reactive/propose with NO context (mimicking the watcher)
    r = await client.post(
        "/reactive/propose",
        json={
            "event_id": ev["id"],
            "policy_name": "critical_infrastructure",
            "default_vehicle_id": vid,
            # context deliberately omitted
        },
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text

    # Re-fetch the event — its threat level must be unchanged
    r = await client.get(f"/perception/events/{ev['id']}", headers=admin_headers)
    after = r.json()
    assert after["threat_level"] == original_level, (
        f"event was downgraded: {original_level} -> {after['threat_level']} "
        f"(score {original_score} -> {after['threat_score']})"
    )
    assert after["threat_score"] == original_score

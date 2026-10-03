"""
Integration tests for the Perception API and PerceptionService.

All tests run against the real FastAPI app with an isolated SQLite
database (see tests/conftest.py). No network, no ML, no hardware.
"""
import uuid

import pytest


pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ingest_payload(**overrides):
    """Return a valid ingest payload, allowing field overrides."""
    base = {
        "sensor_id": f"cam-{uuid.uuid4().hex[:6]}",
        "sensor_type": "camera",
        "object_class": "vehicle",
        "confidence": 0.9,
        "local_x": 100.0,
        "local_y": 200.0,
        "local_z": 0.0,
        "lat": 51.5123,
        "lng": -0.1210,
        "alt_msl": 5.0,
        "heading_deg": 90.0,
        "speed_mps": 12.0,
        "details": {"bbox": [0, 0, 50, 50]},
    }
    base.update(overrides)
    return base


async def _create_event(client, headers, **overrides):
    r = await client.post(
        "/perception/events",
        json=_ingest_payload(**overrides),
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

async def test_ingest_requires_auth(client):
    r = await client.post("/perception/events", json=_ingest_payload())
    assert r.status_code == 401


async def test_list_requires_auth(client):
    r = await client.get("/perception/events")
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Ingestion
# ---------------------------------------------------------------------------

async def test_ingest_creates_event(client, admin_headers):
    body = await _create_event(client, admin_headers)
    assert body["id"]
    assert body["sensor_type"] == "camera"
    assert body["object_class"] == "vehicle"
    assert body["confidence"] == 0.9
    assert body["status"] == "new"
    # Understanding service auto-classifies at ingest time.
    # For a vehicle with 0.9 confidence: +0.05 (vehicle) + 0.10 (high conf) = 0.15 -> benign
    assert body["threat_level"] == "benign"
    assert body["threat_score"] is not None
    assert 0.0 <= body["threat_score"] <= 1.0
    assert body["position"]["lat"] == 51.5123
    assert body["motion"]["heading_deg"] == 90.0
    assert body["created_by"] == "test_admin"


async def test_ingest_accepts_all_sensor_types(client, admin_headers):
    for stype in ("camera", "thermal", "lidar", "acoustic", "radar", "rf"):
        body = await _create_event(client, admin_headers, sensor_type=stype)
        assert body["sensor_type"] == stype


async def test_ingest_rejects_invalid_sensor_type(client, admin_headers):
    r = await client.post(
        "/perception/events",
        json=_ingest_payload(sensor_type="magic"),
        headers=admin_headers,
    )
    # Pydantic pattern rejects before it reaches the service
    assert r.status_code == 422


async def test_ingest_rejects_confidence_out_of_range(client, admin_headers):
    r = await client.post(
        "/perception/events",
        json=_ingest_payload(confidence=1.5),
        headers=admin_headers,
    )
    assert r.status_code == 422

    r = await client.post(
        "/perception/events",
        json=_ingest_payload(confidence=-0.1),
        headers=admin_headers,
    )
    assert r.status_code == 422


async def test_ingest_rejects_missing_required_fields(client, admin_headers):
    r = await client.post(
        "/perception/events",
        json={"sensor_id": "cam-1"},  # missing many fields
        headers=admin_headers,
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

async def test_get_event(client, admin_headers):
    created = await _create_event(client, admin_headers)
    r = await client.get(
        f"/perception/events/{created['id']}",
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["id"] == created["id"]


async def test_get_unknown_event_returns_404(client, admin_headers):
    r = await client.get(
        "/perception/events/does-not-exist",
        headers=admin_headers,
    )
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

async def test_transition_status(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    for new_status in ("tracking", "lost", "resolved", "dismissed", "escalated"):
        r = await client.patch(
            f"/perception/events/{ev['id']}/status",
            json={"status": new_status},
            headers=admin_headers,
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == new_status


async def test_transition_to_invalid_status_fails(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    r = await client.patch(
        f"/perception/events/{ev['id']}/status",
        json={"status": "wiggling"},
        headers=admin_headers,
    )
    # Pydantic pattern blocks it before the service sees it
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Threat classification
# ---------------------------------------------------------------------------

async def test_set_threat(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    r = await client.patch(
        f"/perception/events/{ev['id']}/threat",
        json={"threat_level": "hostile", "threat_score": 0.95},
        headers=admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["threat_level"] == "hostile"
    assert body["threat_score"] == 0.95


async def test_set_threat_rejects_invalid_level(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    r = await client.patch(
        f"/perception/events/{ev['id']}/threat",
        json={"threat_level": "apocalyptic"},
        headers=admin_headers,
    )
    assert r.status_code == 422


async def test_set_threat_rejects_invalid_score(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    r = await client.patch(
        f"/perception/events/{ev['id']}/threat",
        json={"threat_level": "hostile", "threat_score": 1.5},
        headers=admin_headers,
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Listing and filters
# ---------------------------------------------------------------------------

async def test_list_returns_created_events(client, admin_headers):
    a = await _create_event(client, admin_headers, sensor_id="cam-a")
    b = await _create_event(client, admin_headers, sensor_id="cam-b")

    r = await client.get("/perception/events", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    ids = [e["id"] for e in body["items"]]
    assert a["id"] in ids
    assert b["id"] in ids
    assert body["pagination"]["total"] >= 2


async def test_list_filter_by_sensor_id(client, admin_headers):
    await _create_event(client, admin_headers, sensor_id="unique-sensor-xyz")

    r = await client.get(
        "/perception/events?sensor_id=unique-sensor-xyz",
        headers=admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["pagination"]["total"] == 1
    assert body["items"][0]["sensor_id"] == "unique-sensor-xyz"


async def test_list_filter_by_object_class(client, admin_headers):
    await _create_event(client, admin_headers, object_class="person")
    await _create_event(client, admin_headers, object_class="vehicle")

    r = await client.get(
        "/perception/events?object_class=person",
        headers=admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    for it in body["items"]:
        assert it["object_class"] == "person"


async def test_list_filter_by_status(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    await client.patch(
        f"/perception/events/{ev['id']}/status",
        json={"status": "escalated"},
        headers=admin_headers,
    )

    r = await client.get(
        "/perception/events?status=escalated",
        headers=admin_headers,
    )
    assert r.status_code == 200
    for it in r.json()["items"]:
        assert it["status"] == "escalated"


async def test_list_pagination(client, admin_headers):
    for _ in range(5):
        await _create_event(client, admin_headers)

    r = await client.get(
        "/perception/events?limit=2&offset=0",
        headers=admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["items"]) == 2
    assert body["pagination"]["limit"] == 2
    assert body["pagination"]["has_more"] is True


async def test_list_active_events(client, admin_headers):
    # One stays new, one transitions to tracking, one resolved
    a = await _create_event(client, admin_headers)
    b = await _create_event(client, admin_headers)
    c = await _create_event(client, admin_headers)

    await client.patch(
        f"/perception/events/{b['id']}/status",
        json={"status": "tracking"},
        headers=admin_headers,
    )
    await client.patch(
        f"/perception/events/{c['id']}/status",
        json={"status": "resolved"},
        headers=admin_headers,
    )

    r = await client.get("/perception/events/active", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    ids = [e["id"] for e in body["items"]]
    assert a["id"] in ids
    assert b["id"] in ids
    assert c["id"] not in ids

# ---------------------------------------------------------------------------
# Mission correlation
# ---------------------------------------------------------------------------

async def test_link_event_to_mission(client, admin_headers):
    ev = await _create_event(client, admin_headers)
    r = await client.post(
        f"/perception/events/{ev['id']}/link-mission",
        json={"mission_id": "mission-abc-123"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["mission_id"] == "mission-abc-123"


async def test_link_unknown_event_returns_400(client, admin_headers):
    r = await client.post(
        "/perception/events/does-not-exist/link-mission",
        json={"mission_id": "mission-abc-123"},
        headers=admin_headers,
    )
    assert r.status_code == 400

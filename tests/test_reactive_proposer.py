"""
Integration tests for the ReactiveMissionProposer and its API.
"""
import uuid
import pytest


pytestmark = pytest.mark.asyncio


async def _make_vehicle(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"r_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    return r.json()["vehicle_id"]


async def _make_event(client, admin_headers, **overrides):
    payload = {
        "sensor_id": f"cam-{uuid.uuid4().hex[:6]}",
        "sensor_type": "camera",
        "object_class": "vehicle",
        "confidence": 0.9,
        "local_x": 100.0,
        "local_y": 200.0,
        "local_z": 0.0,
        "speed_mps": 20.0,
    }
    payload.update(overrides)
    r = await client.post("/perception/events", json=payload, headers=admin_headers)
    assert r.status_code == 200
    return r.json()


async def test_propose_tier_0_no_mission(client, admin_headers):
    """A benign event should not trigger a mission."""
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_event(client, admin_headers, object_class="person", speed_mps=1.0)

    r = await client.post(
        "/reactive/propose",
        json={
            "event_id": ev["id"],
            "policy_name": "critical_infrastructure",
            "default_vehicle_id": vid,
            "context": {"is_daylight": True, "site_zone": "perimeter"},
        },
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # tier 0 or 1 -> no mission
    assert body["proposal"]["tier"] < 2
    assert body["mission"] is None


async def test_propose_tier_3_creates_mission(client, admin_headers):
    """A suspicious event under CI policy should create a response mission."""
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_event(client, admin_headers, speed_mps=25.0)

    r = await client.post(
        "/reactive/propose",
        json={
            "event_id": ev["id"],
            "policy_name": "critical_infrastructure",
            "default_vehicle_id": vid,
            "context": {"is_daylight": False, "site_zone": "perimeter", "baseline_speed_mps": 8.0},
        },
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["proposal"]["tier"] >= 2
    assert body["mission"] is not None
    assert body["mission"]["state"] == "awaiting_approval"
    assert body["mission"]["mission_type"] == "response"
    assert body["mission"]["task_count"] == 6


async def test_propose_links_event_to_mission(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_event(client, admin_headers, speed_mps=30.0)

    r = await client.post(
        "/reactive/propose",
        json={
            "event_id": ev["id"],
            "policy_name": "critical_infrastructure",
            "default_vehicle_id": vid,
            "context": {
                "is_daylight": False,
                "site_zone": "perimeter",
                "baseline_speed_mps": 8.0,
            },
        },
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mission"] is not None, body
    mission_id = body["mission"]["id"]

    # Fetch the event, confirm it is now linked
    r = await client.get(f"/perception/events/{ev['id']}", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["mission_id"] == mission_id


async def test_propose_unknown_event_returns_400(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await client.post(
        "/reactive/propose",
        json={
            "event_id": "does-not-exist",
            "policy_name": "critical_infrastructure",
            "default_vehicle_id": vid,
        },
        headers=admin_headers,
    )
    assert r.status_code == 400


async def test_propose_unknown_policy_returns_400(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_event(client, admin_headers)
    r = await client.post(
        "/reactive/propose",
        json={
            "event_id": ev["id"],
            "policy_name": "made_up_policy",
            "default_vehicle_id": vid,
        },
        headers=admin_headers,
    )
    assert r.status_code == 400

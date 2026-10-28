"""
End-to-end integration for the Decision Audit Layer.

Proves that a perception event produces a chain of decision records
that grows as the pipeline processes it.
"""
import uuid
import pytest


pytestmark = pytest.mark.asyncio


async def _make_vehicle(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"audit_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    return r.json()["vehicle_id"]


async def _ingest_hostile_event(client, admin_headers):
    r = await client.post("/perception/events", json={
        "sensor_id": f"cam-{uuid.uuid4().hex[:6]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        "local_x": 100.0,
        "local_y": 150.0,
        "local_z": 0.0,
        "speed_mps": 22.0,
    }, headers=admin_headers)
    assert r.status_code == 200
    return r.json()


async def test_decision_chain_grows_through_pipeline(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _ingest_hostile_event(client, admin_headers)

    # Trigger the reactive proposer directly
    r = await client.post("/reactive/propose", json={
        "event_id": ev["id"],
        "policy_name": "critical_infrastructure",
        "context": {
            "is_daylight": False,
            "site_zone": "restricted",
            "baseline_speed_mps": 8.0,
            "repeat_offender": True,
        },
        "default_vehicle_id": vid,
    }, headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mission"] is not None, body

    mission_id = body["mission"]["id"]

    # A chain should now exist for the perception event
    r = await client.get(
        f"/decision-audit/chains?perception_event_id={ev['id']}",
        headers=admin_headers,
    )
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1, items
    decision_id = items[0]["decision_id"]

    # Fetch the full chain
    r = await client.get(
        f"/decision-audit/chains/{decision_id}",
        headers=admin_headers,
    )
    chain = r.json()
    node_types = [n["node_type"] for n in chain["nodes"]]

    # Required nodes present
    assert "perception" in node_types
    assert "assessment" in node_types
    assert "policy" in node_types
    assert "plan" in node_types
    assert "pcs" in node_types

    # The chain is not yet closed (no approval, no execution)
    assert chain["closed"] is False
    assert chain["mission_id"] == mission_id


async def test_approval_appends_node(client, admin_headers, commander_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _ingest_hostile_event(client, admin_headers)

    r = await client.post("/reactive/propose", json={
        "event_id": ev["id"],
        "policy_name": "critical_infrastructure",
        "context": {"is_daylight": False, "site_zone": "perimeter",
                    "baseline_speed_mps": 8.0},
        "default_vehicle_id": vid,
    }, headers=admin_headers)
    body = r.json()
    assert body["mission"] is not None
    mission_id = body["mission"]["id"]

    # Get the decision_id for this event
    r = await client.get(
        f"/decision-audit/chains?perception_event_id={ev['id']}",
        headers=admin_headers,
    )
    decision_id = r.json()["items"][0]["decision_id"]

    # Get node count before approval
    r = await client.get(f"/decision-audit/chains/{decision_id}",
                         headers=admin_headers)
    before = r.json()["node_count"]

    # Approve the mission
    r = await client.post(f"/missions/{mission_id}/approve",
                          headers=commander_headers)
    assert r.status_code == 200

    # Node count should have grown by at least one (the approval node)
    r = await client.get(f"/decision-audit/chains/{decision_id}",
                         headers=admin_headers)
    after = r.json()["node_count"]
    assert after > before

    # And that new node should be of type "approval"
    chain = r.json()
    node_types = [n["node_type"] for n in chain["nodes"]]
    assert "approval" in node_types


async def test_chain_requires_auth(client):
    r = await client.get("/decision-audit/chains")
    assert r.status_code == 401


async def test_unknown_chain_returns_404(client, admin_headers):
    r = await client.get("/decision-audit/chains/does-not-exist",
                         headers=admin_headers)
    assert r.status_code == 404

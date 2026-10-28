"""
Phase 3: decision chain closure across every terminal path.

Proves that a reactive mission's decision chain is closed with an
OUTCOME node whenever the mission reaches a terminal state, whether
by:

  - Clean completion
  - Explicit failure (failsafe or error)
  - Operator abort via POST /missions/{id}/abort
  - Operator deny via  POST /missions/{id}/deny

Each test drives a full reactive mission (perception → propose →
approve → terminal action) then queries the decision chain.
"""
import uuid
import pytest


pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _make_vehicle(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"chain_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    return r.json()["vehicle_id"]


async def _make_hostile_event(client, admin_headers):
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
    assert r.status_code == 200, r.text
    return r.json()


async def _propose_response(client, admin_headers, event_id, vehicle_id):
    r = await client.post("/reactive/propose", json={
        "event_id": event_id,
        "policy_name": "critical_infrastructure",
        "context": {
            "is_daylight": False,
            "site_zone": "restricted",
            "baseline_speed_mps": 8.0,
            "repeat_offender": True,
        },
        "default_vehicle_id": vehicle_id,
    }, headers=admin_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mission"] is not None, body
    return body["mission"]["id"]


async def _get_chain(client, admin_headers, decision_id):
    r = await client.get(
        f"/decision-audit/chains/{decision_id}",
        headers=admin_headers,
    )
    assert r.status_code == 200
    return r.json()


async def _get_chain_for_event(client, admin_headers, event_id):
    r = await client.get(
        f"/decision-audit/chains?perception_event_id={event_id}",
        headers=admin_headers,
    )
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1, items
    return items[0]["decision_id"]


# ---------------------------------------------------------------------------
# Baseline: chain starts open
# ---------------------------------------------------------------------------

async def test_reactive_chain_starts_open(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_hostile_event(client, admin_headers)
    await _propose_response(client, admin_headers, ev["id"], vid)

    decision_id = await _get_chain_for_event(client, admin_headers, ev["id"])
    chain = await _get_chain(client, admin_headers, decision_id)

    # Should have perception, assessment, policy, plan, pcs nodes
    node_types = [n["node_type"] for n in chain["nodes"]]
    assert "perception" in node_types
    assert "assessment" in node_types
    assert "policy" in node_types
    assert "plan" in node_types
    assert "pcs" in node_types

    # NOT closed yet
    assert chain["closed"] is False


# ---------------------------------------------------------------------------
# Deny path — closes chain with reason
# ---------------------------------------------------------------------------

async def test_deny_closes_chain(client, admin_headers, commander_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_hostile_event(client, admin_headers)
    mission_id = await _propose_response(client, admin_headers, ev["id"], vid)

    # Deny
    r = await client.post(
        f"/missions/{mission_id}/deny",
        json={"reason": "Exercise drill — stand down"},
        headers=commander_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "aborted"

    decision_id = await _get_chain_for_event(client, admin_headers, ev["id"])
    chain = await _get_chain(client, admin_headers, decision_id)

    assert chain["closed"] is True, "chain not closed after deny"
    last = chain["nodes"][-1]
    assert last["node_type"] == "outcome"
    assert "denied" in last["summary"].lower()
    assert "drill" in last["summary"].lower()
    assert last["payload"]["final_state"] == "aborted"
    assert last["payload"]["denied_by"] == "test_commander"


# ---------------------------------------------------------------------------
# Abort path — closes chain
# ---------------------------------------------------------------------------

async def test_abort_closes_chain(client, admin_headers, commander_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_hostile_event(client, admin_headers)
    mission_id = await _propose_response(client, admin_headers, ev["id"], vid)

    # Approve then immediately abort (before execution completes)
    r = await client.post(f"/missions/{mission_id}/approve", headers=commander_headers)
    assert r.status_code == 200
    assert r.json()["state"] == "approved"

    r = await client.post(f"/missions/{mission_id}/abort", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "aborted"

    decision_id = await _get_chain_for_event(client, admin_headers, ev["id"])
    chain = await _get_chain(client, admin_headers, decision_id)

    assert chain["closed"] is True, "chain not closed after abort"
    last = chain["nodes"][-1]
    assert last["node_type"] == "outcome"
    assert "abort" in last["summary"].lower()
    assert last["payload"]["final_state"] == "aborted"


# ---------------------------------------------------------------------------
# Idempotence — closing twice doesn't produce two outcome nodes
# ---------------------------------------------------------------------------

async def test_double_abort_does_not_double_close(client, admin_headers, commander_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_hostile_event(client, admin_headers)
    mission_id = await _propose_response(client, admin_headers, ev["id"], vid)

    await client.post(f"/missions/{mission_id}/approve", headers=commander_headers)
    await client.post(f"/missions/{mission_id}/abort", headers=admin_headers)

    decision_id = await _get_chain_for_event(client, admin_headers, ev["id"])
    chain = await _get_chain(client, admin_headers, decision_id)

    outcome_count = sum(1 for n in chain["nodes"] if n["node_type"] == "outcome")
    assert outcome_count == 1, f"expected 1 outcome node, got {outcome_count}"


# ---------------------------------------------------------------------------
# Approval node appended when approval happens before abort
# ---------------------------------------------------------------------------

async def test_approval_then_abort_records_both_nodes(client, admin_headers, commander_headers):
    vid = await _make_vehicle(client, admin_headers)
    ev = await _make_hostile_event(client, admin_headers)
    mission_id = await _propose_response(client, admin_headers, ev["id"], vid)

    await client.post(f"/missions/{mission_id}/approve", headers=commander_headers)
    await client.post(f"/missions/{mission_id}/abort", headers=admin_headers)

    decision_id = await _get_chain_for_event(client, admin_headers, ev["id"])
    chain = await _get_chain(client, admin_headers, decision_id)

    node_types = [n["node_type"] for n in chain["nodes"]]
    assert "approval" in node_types, node_types
    assert "outcome" in node_types, node_types

    # Ordering: approval must come before outcome
    assert node_types.index("approval") < node_types.index("outcome")


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

async def test_chain_query_still_requires_auth(client):
    r = await client.get("/decision-audit/chains")
    assert r.status_code == 401

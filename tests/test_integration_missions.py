import uuid
import pytest


pytestmark = pytest.mark.asyncio


async def _make_vehicle(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"mv_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    return r.json()["vehicle_id"]


async def _make_mission(client, admin_headers, vehicle_id, **overrides):
    payload = {
        "name": f"m_{uuid.uuid4().hex[:6]}",
        "objective": "Search a large zone",
        "mission_type": "search",
        "parameters": {
            "center": {"x": 0, "y": 0},
            "width": 200, "height": 200,
            "spacing": 20, "cruise_alt": 30,
        },
        "vehicle_ids": [vehicle_id],
        "use_llm": False,
    }
    payload.update(overrides)
    r = await client.post("/missions", json=payload, headers=admin_headers)
    return r


async def test_create_mission_returns_policy(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await _make_mission(client, admin_headers, vid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "awaiting_approval"
    assert "policy" in body
    assert body["policy"]["requires_approval"] is True
    assert body["policy"]["risk_level"] in ("medium", "high")
    assert body["approval_request_id"]


async def test_approve_mission_transitions_state(client, admin_headers, second_admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await _make_mission(client, admin_headers, vid)
    mid = r.json()["id"]

    r = await client.post(f"/missions/{mid}/approve", headers=second_admin_headers)
    assert r.status_code == 200
    assert r.json()["state"] == "approved"

    # Verify ApprovalRequest is now resolved
    from backend.database import SessionLocal
    from backend.models import ApprovalRequest, ApprovalStatus
    db = SessionLocal()
    try:
        linked = [a for a in db.query(ApprovalRequest).all()
                  if (a.action_details or {}).get("mission_id") == mid]
        assert len(linked) == 1
        assert linked[0].status == ApprovalStatus.APPROVED
    finally:
        db.close()


async def test_deny_mission_transitions_to_aborted(client, admin_headers, second_admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await _make_mission(client, admin_headers, vid)
    mid = r.json()["id"]

    r = await client.post(
        f"/missions/{mid}/deny",
        json={"reason": "Weather too rough"},
        headers=second_admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["state"] == "aborted"

    # Verify mission ended with a clear error
    r = await client.get(f"/missions/{mid}", headers=admin_headers)
    assert "denied" in (r.json().get("error_message") or "").lower()


async def test_approve_twice_fails(client, admin_headers, second_admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await _make_mission(client, admin_headers, vid)
    mid = r.json()["id"]

    r1 = await client.post(f"/missions/{mid}/approve", headers=second_admin_headers)
    assert r1.status_code == 200

    r2 = await client.post(f"/missions/{mid}/approve", headers=second_admin_headers)
    assert r2.status_code == 400


async def test_abort_terminal_mission_fails(client, admin_headers, second_admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await _make_mission(client, admin_headers, vid)
    mid = r.json()["id"]

    # Deny directly (no approve) — puts mission in aborted terminal state
    r = await client.post(
        f"/missions/{mid}/deny",
        json={"reason": "x"},
        headers=second_admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["state"] == "aborted"

    # Now abort should fail (already aborted)
    r = await client.post(f"/missions/{mid}/abort", headers=admin_headers)
    assert r.status_code == 400


async def test_mission_events_include_policy_evaluation(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await _make_mission(client, admin_headers, vid)
    mid = r.json()["id"]

    r = await client.get(f"/missions/{mid}/events", headers=admin_headers)
    assert r.status_code == 200
    events = r.json()
    types = [e["event_type"] for e in events]
    assert "plan_validated" in types
    assert "policy_evaluated" in types
    assert "approval_requested" in types


async def test_invalid_mission_type_returns_422(client, admin_headers):
    vid = await _make_vehicle(client, admin_headers)
    r = await client.post(
        "/missions",
        json={
            "name": "bad",
            "objective": "x",
            "mission_type": "malicious_type",
            "vehicle_ids": [vid],
            "use_llm": False,
        },
        headers=admin_headers,
    )
    assert r.status_code == 422

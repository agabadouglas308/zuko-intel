"""Regression tests for the audit fixes.

Each test here failed (or would have failed) before the corresponding
change: service principal provisioning, PCS enforcement, pause state,
vehicle leasing, deny ergonomics, and the role policy.
"""
import uuid

import pytest

from backend.services.mce_service import mce_service
from backend.services.mission_policy_service import mission_policy_service

pytestmark = pytest.mark.asyncio


async def _vehicle(client, headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"fx_{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()["vehicle_id"]


async def _inspect(client, headers, vid, **overrides):
    payload = {
        "name": f"fx_{uuid.uuid4().hex[:6]}",
        "objective": "inspect a point",
        "mission_type": "inspect",
        "parameters": {"target": {"x": 0, "y": 10, "z": 8}, "hover_seconds": 1},
        "vehicle_id": vid,
        "use_llm": False,
    }
    payload.update(overrides)
    return await client.post("/missions", json=payload, headers=headers)


async def test_system_principal_is_provisioned():
    from backend.database import SessionLocal
    from backend.services.principal_service import ensure_system_principal

    db = SessionLocal()
    try:
        first = ensure_system_principal(db)
        second = ensure_system_principal(db)
        assert first.username == "system_mce"
        assert first.role == "admin"
        assert first.is_active
        assert second.id == first.id
    finally:
        db.close()


async def test_pcs_violation_blocks_creation(client, admin_headers):
    vid = await _vehicle(client, admin_headers)
    r = await _inspect(
        client, admin_headers, vid,
        parameters={"target": {"x": 0, "y": 10, "z": 500},
                    "cruise_alt": 500, "inspect_alt": 500},
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["violations"]
    assert any("altitude" in v for v in detail["violations"])


async def test_pcs_override_requires_admin_and_reason(client, admin_headers, operator_headers):
    vid = await _vehicle(client, admin_headers)
    bad = {"target": {"x": 0, "y": 10, "z": 500}, "cruise_alt": 500, "inspect_alt": 500}

    r = await _inspect(client, admin_headers, vid, parameters=bad, pcs_override=True)
    assert r.status_code == 422  # no reason

    r = await _inspect(
        client, admin_headers, vid, parameters=bad,
        pcs_override=True, pcs_override_reason="short",
    )
    assert r.status_code == 422  # reason too short

    r = await _inspect(
        client, operator_headers, vid, parameters=bad,
        pcs_override=True, pcs_override_reason="operator should not be able to do this",
    )
    assert r.status_code == 403

    r = await _inspect(
        client, admin_headers, vid, parameters=bad,
        pcs_override=True,
        pcs_override_reason="accepting altitude risk for this test sortie",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "awaiting_approval"

    from backend.database import SessionLocal
    from backend.models import MissionV2 as Mission

    db = SessionLocal()
    try:
        mission = db.query(Mission).filter(Mission.id == body["id"]).first()
        assert mission.constraints["_pcs_override"]["by"]
        assert "altitude" in " ".join(mission.constraints["_pcs_override"]["violations"])
        assert mission.constraints["_pcs"]["valid"] is False
    finally:
        db.close()


async def test_approval_revalidates_pcs(client, admin_headers, second_admin_headers):
    vid = await _vehicle(client, admin_headers)
    r = await _inspect(client, admin_headers, vid)
    assert r.status_code == 200, r.text
    mid = r.json()["id"]

    # Tighten the stored constraint after creation: approval must notice.
    from backend.database import SessionLocal
    from backend.models import MissionV2 as Mission

    db = SessionLocal()
    try:
        mission = db.query(Mission).filter(Mission.id == mid).first()
        constraints = dict(mission.constraints or {})
        constraints["max_altitude"] = 1.0
        mission.constraints = constraints
        db.commit()
    finally:
        db.close()

    r = await client.post(f"/missions/{mid}/approve", headers=second_admin_headers)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["violations"]


async def test_pause_transitions_state(client, admin_headers):
    vid = await _vehicle(client, admin_headers)
    r = await _inspect(client, admin_headers, vid)
    mid = r.json()["id"]

    # Pausing a non-executing mission is rejected.
    r = await client.post(f"/missions/{mid}/pause", headers=admin_headers)
    assert r.status_code == 400

    from backend.database import SessionLocal
    from backend.models import MissionV2 as Mission, MissionState

    db = SessionLocal()
    try:
        mission = db.query(Mission).filter(Mission.id == mid).first()
        mission.state = MissionState.EXECUTING
        db.commit()
    finally:
        db.close()

    r = await client.post(f"/missions/{mid}/pause", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "paused"
    assert (await client.get(f"/missions/{mid}", headers=admin_headers)).json()["state"] == "paused"

    r = await client.post(f"/missions/{mid}/resume", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "executing"

    mce_service.pause_mission(mid)
    mce_service.resume_mission(mid)


async def test_vehicle_lock_blocks_execute(client, admin_headers, second_admin_headers):
    vid = await _vehicle(client, admin_headers)
    r = await _inspect(client, admin_headers, vid)
    mid = r.json()["id"]

    r = await client.post(f"/missions/{mid}/approve", headers=second_admin_headers)
    assert r.status_code == 200, r.text

    mce_service._vehicle_locks[vid] = "some-other-mission"
    try:
        r = await client.post(f"/missions/{mid}/execute", headers=admin_headers)
        assert r.status_code == 409, r.text
        assert vid in r.json()["detail"]["conflicts"]
    finally:
        mce_service._vehicle_locks.pop(vid, None)


async def test_deny_without_body(client, admin_headers, second_admin_headers):
    vid = await _vehicle(client, admin_headers)
    r = await _inspect(client, admin_headers, vid)
    mid = r.json()["id"]

    r = await client.post(f"/missions/{mid}/deny", headers=second_admin_headers)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "aborted"


async def test_high_risk_accepts_approver_role():
    assert "approver" in mission_policy_service.APPROVERS_BY_RISK["high"]


async def test_telemetry_history_since_is_optional(client, admin_headers):
    vid = await _vehicle(client, admin_headers)
    r = await client.get(f"/sim/vehicles/{vid}/telemetry/history", headers=admin_headers)
    assert r.status_code == 200, r.text
    assert "items" in r.json()


# ---------------------------------------------------------------------------
# Reactive (perception -> response) path
# ---------------------------------------------------------------------------

_HOSTILE_CONTEXT = {
    "site_zone": "restricted",
    "is_daylight": False,
    "patrol_window_active": False,
    "baseline_speed_mps": 5.0,
    "repeat_offender": True,
}


async def _hostile_event(client, headers, **overrides):
    payload = {
        "sensor_id": f"FX-CAM-{uuid.uuid4().hex[:4]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        "local_x": 10.0,
        "local_y": 20.0,
        "local_z": 40.0,
        "speed_mps": 15.0,
        "context": dict(_HOSTILE_CONTEXT),
    }
    payload.update(overrides)
    r = await client.post("/perception/events", json=payload, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_watcher_proposal_is_tenant_scoped_and_approvable(
    client, admin_headers, second_admin_headers
):
    """System-initiated proposals must be visible to humans and queued."""
    vid = await _vehicle(client, admin_headers)
    event = await _hostile_event(client, admin_headers)

    from backend.database import SessionLocal
    from backend.services.reactive_mission_proposer import reactive_mission_proposer

    db = SessionLocal()
    try:
        result = reactive_mission_proposer.propose(
            db=db,
            event_id=event["id"],
            policy_name="critical_infrastructure",
            current_user=None,          # exactly how the watcher calls it
            default_vehicle_id=vid,
        )
    finally:
        db.close()

    mission = result["mission"]
    assert mission, result
    assert mission["tenant_id"], "watcher mission must be tenant-scoped"
    assert mission["approval_request_id"]

    mid = mission["id"]
    r = await client.get(f"/missions/{mid}", headers=admin_headers)
    assert r.status_code == 200, "watcher mission is invisible to its tenant admin"

    r = await client.get("/approval/pending", headers=admin_headers)
    pending_ids = [x["request_id"] for x in r.json()]
    assert mission["approval_request_id"] in pending_ids

    r = await client.post(f"/missions/{mid}/approve", headers=second_admin_headers)
    assert r.status_code == 200, r.text

    # The decision chain's approval node must carry the real request id.
    r = await client.get(f"/decision-audit/chains?mission_id={mid}", headers=admin_headers)
    did = r.json()["items"][0]["decision_id"]
    r = await client.get(f"/decision-audit/chains/{did}", headers=admin_headers)
    approval_nodes = [n for n in r.json()["nodes"] if n["node_type"] == "approval"]
    assert approval_nodes, "approval node missing from chain"
    assert approval_nodes[0]["payload"]["approval_request_id"] == mission["approval_request_id"]
    assert approval_nodes[0]["payload"]["role"] == "admin"


async def test_wgs84_event_targets_converted_coordinates(client, admin_headers):
    """A lat/lng-only fix must be converted, not defaulted to the origin."""
    vid = await _vehicle(client, admin_headers)
    lat, lng, alt = 51.5084, -0.1278, 60.0
    payload = {
        "sensor_id": f"FX-WGS-{uuid.uuid4().hex[:4]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        "lat": lat, "lng": lng, "alt_msl": alt,
        "speed_mps": 15.0,
        "context": dict(_HOSTILE_CONTEXT),
    }
    r = await client.post("/perception/events", json=payload, headers=admin_headers)
    assert r.status_code == 200, r.text
    event = r.json()

    r = await client.post(
        "/reactive/propose",
        json={"event_id": event["id"], "default_vehicle_id": vid},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    mission = r.json()["mission"]
    assert mission["target_source"] == "wgs84_to_local"

    from backend.services.geo_service import geo_service

    expected = geo_service.global_to_local(lat, lng, alt)
    assert abs(mission["target"]["x"] - expected["x"]) < 1e-6
    assert abs(mission["target"]["y"] - expected["y"]) < 1e-6
    assert abs(mission["target"]["y"]) > 50, "converted target collapsed to the origin"


async def test_proposal_without_position_is_rejected(client, admin_headers):
    vid = await _vehicle(client, admin_headers)
    payload = {
        "sensor_id": f"FX-NOFIX-{uuid.uuid4().hex[:4]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        "speed_mps": 15.0,
        "context": dict(_HOSTILE_CONTEXT),
    }
    r = await client.post("/perception/events", json=payload, headers=admin_headers)
    assert r.status_code == 200, r.text
    event = r.json()

    r = await client.post(
        "/reactive/propose",
        json={"event_id": event["id"], "default_vehicle_id": vid},
        headers=admin_headers,
    )
    assert r.status_code == 400, r.text
    assert "position fix" in r.text


async def _unknown_event(client, headers):
    """Drone + high confidence, no hostile context => unknown, tier 2."""
    payload = {
        "sensor_id": f"FX-UNK-{uuid.uuid4().hex[:4]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        "local_x": 5.0,
        "local_y": 5.0,
        "local_z": 20.0,
    }
    r = await client.post("/perception/events", json=payload, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


async def test_reactive_reports_requested_and_planned_action(client, admin_headers):
    """The ROE may request an intercept; the plan must say what it will fly."""
    vid = await _vehicle(client, admin_headers)
    event = await _hostile_event(client, admin_headers)

    r = await client.post(
        "/reactive/propose",
        json={"event_id": event["id"], "default_vehicle_id": vid},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    mission = r.json()["mission"]

    assert mission["requested_action"] == "intercept_non_kinetic"
    assert mission["planned_action"] == "observe"
    assert mission["action_note"]
    assert mission["approval_requirement"] == "human"

    # The approval queue must carry the same distinction.
    r = await client.get("/approval/pending", headers=admin_headers)
    linked = [p for p in r.json()
              if (p.get("action_details") or {}).get("mission_id") == mission["id"]]
    assert linked
    details = linked[0]["action_details"]
    assert details["requested_action"] == "intercept_non_kinetic"
    assert details["planned_action"] == "observe"
    assert details["authority"] == "approver_commander"


async def test_chain_plan_payload_has_tasks_and_initiator(client, admin_headers):
    vid = await _vehicle(client, admin_headers)
    event = await _hostile_event(client, admin_headers)
    r = await client.post(
        "/reactive/propose",
        json={"event_id": event["id"], "default_vehicle_id": vid},
        headers=admin_headers,
    )
    mid = r.json()["mission"]["id"]

    r = await client.get(f"/decision-audit/chains?mission_id={mid}", headers=admin_headers)
    did = r.json()["items"][0]["decision_id"]
    r = await client.get(f"/decision-audit/chains/{did}", headers=admin_headers)
    plan = [n for n in r.json()["nodes"] if n["node_type"] == "plan"][-1]
    payload = plan["payload"]
    assert len(payload["tasks"]) >= 1
    assert payload["requested_by"] == "test_admin"
    assert payload["requested_action"] == "intercept_non_kinetic"
    assert payload["planned_action"] == "observe"


async def test_standing_authority_is_advisory_by_default(client, admin_headers):
    """A tier-2 proposal is within standing authority, but still needs a human."""
    vid = await _vehicle(client, admin_headers)
    event = await _unknown_event(client, admin_headers)

    r = await client.post(
        "/reactive/propose",
        json={"event_id": event["id"], "policy_name": "border_security",
              "default_vehicle_id": vid},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    # The policy declares a ceiling, but it is not active by default.
    assert body["proposal"]["standing_authorized"] is False
    assert body["mission"]["approval_requirement"] == "human"
    assert body["mission"]["state"] == "awaiting_approval"
    assert body["mission"]["approval_request_id"]


async def test_standing_authority_can_auto_approve_when_enabled(
    client, admin_headers, monkeypatch
):
    from backend.config import settings

    monkeypatch.setattr(settings, "AUTO_APPROVE_WITHIN_STANDING_AUTHORITY", True)

    vid = await _vehicle(client, admin_headers)
    event = await _unknown_event(client, admin_headers)
    r = await client.post(
        "/reactive/propose",
        json={"event_id": event["id"], "policy_name": "border_security",
              "default_vehicle_id": vid},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    mission = r.json()["mission"]
    assert mission["approval_requirement"] == "standing_authority"
    assert mission["state"] == "approved"
    assert mission["approval_request_id"] is None

    # The chain records who approved it, and the timeline explains why.
    r = await client.get(f"/decision-audit/chains?mission_id={mission['id']}",
                         headers=admin_headers)
    did = r.json()["items"][0]["decision_id"]
    r = await client.get(f"/decision-audit/chains/{did}", headers=admin_headers)
    approvals = [n for n in r.json()["nodes"] if n["node_type"] == "approval"]
    assert approvals and approvals[0]["actor"] == "standing_authority"

    r = await client.get(f"/missions/{mission['id']}/events", headers=admin_headers)
    types = [e["event_type"] for e in r.json()]
    assert "auto_approved_standing_authority" in types

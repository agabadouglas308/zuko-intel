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

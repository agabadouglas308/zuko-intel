"""
End-to-end integration for configurable policies.

Proves that:
  1. A policy can be edited via the API.
  2. The change takes effect immediately in the reaction policy engine.
  3. The old version is preserved for forensic review.
"""
import uuid
import pytest


pytestmark = pytest.mark.asyncio


def _config(max_tier: int, hostile_tier: int, config_name: str = "Integration Test Policy"):
    return {
        "name": config_name,
        "threat_to_tier": {
            "benign": 0,
            "unknown": 1,
            "suspicious": 3,
            "hostile": hostile_tier,
        },
        "max_authorized_tier": max_tier,
        "standing_authorized_up_to": 2,
        "immutable_prohibitions": ["kinetic_intercept"],
    }


async def test_policy_edit_flows_to_reaction_engine(client, admin_headers):
    """Editing a policy must be reflected in the next evaluate() call."""
    name = f"integration_{uuid.uuid4().hex[:6]}"

    # 1. Create a policy where hostile -> tier 3 (warn)
    r = await client.post(
        "/policy",
        json={
            "name": name,
            "display_name": "Integration Test Policy",
            "config": _config(max_tier=5, hostile_tier=3),
        },
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text

    # 2. Evaluate hostile against this policy -> should be tier 3
    from backend.services.reaction_policy_service import reaction_policy_service
    r1 = reaction_policy_service.evaluate("hostile", name)
    assert r1["tier"] == 3, r1
    assert r1["tier_name"] == "warn"

    # 3. Update the policy -> hostile now maps to tier 5 (non-kinetic)
    new_config = _config(max_tier=5, hostile_tier=5)
    r = await client.put(
        f"/policy/{name}",
        json={"config": new_config, "reason": "Raise hostile to non-kinetic"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["current_version"] == 2

    # 4. Same evaluate() call now returns tier 5
    r2 = reaction_policy_service.evaluate("hostile", name)
    assert r2["tier"] == 5, r2
    assert r2["tier_name"] == "non_kinetic"

    # 5. Historical version 1 is still available and shows the old mapping
    r = await client.get(f"/policy/{name}/versions/1", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["config"]["threat_to_tier"]["hostile"] == 3


async def test_policy_deactivation_does_not_break_evaluate(client, admin_headers):
    """A deactivated policy still works because evaluate() doesn't check the flag."""
    name = f"inactive_{uuid.uuid4().hex[:6]}"
    r = await client.post(
        "/policy",
        json={
            "name": name,
            "display_name": "Inactive Test",
            "config": _config(max_tier=4, hostile_tier=4),
        },
        headers=admin_headers,
    )
    assert r.status_code == 200

    # Deactivate
    r = await client.post(f"/policy/{name}/deactivate", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["active"] is False

    # evaluate() still works. (Activation flag is advisory for UIs; the
    # engine does not enforce it.)
    from backend.services.reaction_policy_service import reaction_policy_service
    result = reaction_policy_service.evaluate("suspicious", name)
    assert result["tier"] >= 0


async def test_edit_reason_is_captured_in_history(client, admin_headers):
    """The reason for every policy change must be preserved verbatim."""
    name = f"reason_{uuid.uuid4().hex[:6]}"
    await client.post(
        "/policy",
        json={
            "name": name,
            "display_name": "Reason Test",
            "config": _config(max_tier=3, hostile_tier=3),
        },
        headers=admin_headers,
    )

    reason_text = "Site security review on 2026-10-05 at 14:00 UTC"
    await client.put(
        f"/policy/{name}",
        json={"config": _config(max_tier=5, hostile_tier=5), "reason": reason_text},
        headers=admin_headers,
    )

    r = await client.get(f"/policy/{name}/versions", headers=admin_headers)
    versions = r.json()["versions"]
    assert any(v["reason"] == reason_text for v in versions), versions


async def test_full_chain_with_custom_policy(client, admin_headers):
    """
    End-to-end: create a custom policy, use it in a reactive propose,
    verify the tier in the resulting chain.
    """
    # Create vehicle
    v = await client.post(
        "/sim/vehicles",
        json={"name": f"pol_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    vid = v.json()["vehicle_id"]

    # Create a lenient policy: hostile -> tier 2 (track only)
    name = f"lenient_{uuid.uuid4().hex[:6]}"
    await client.post(
        "/policy",
        json={
            "name": name,
            "display_name": "Lenient",
            "config": _config(max_tier=2, hostile_tier=2, config_name="Lenient"),
        },
        headers=admin_headers,
    )

    # Ingest a hostile event
    e = await client.post("/perception/events", json={
        "sensor_id": f"cam-{uuid.uuid4().hex[:6]}",
        "sensor_type": "camera",
        "object_class": "drone",
        "confidence": 0.95,
        "local_x": 100.0, "local_y": 150.0, "local_z": 0.0,
        "speed_mps": 22.0,
    }, headers=admin_headers)
    eid = e.json()["id"]

    # Propose using the lenient policy
    r = await client.post("/reactive/propose", json={
        "event_id": eid,
        "policy_name": name,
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

    # The proposal should reflect the lenient policy, not the built-in one
    assert body["proposal"]["policy_name"] == "Lenient"
    assert body["proposal"]["tier"] <= 2

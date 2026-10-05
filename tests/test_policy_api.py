"""
Integration tests for the Policy API.
"""
import uuid
import pytest


pytestmark = pytest.mark.asyncio


def _valid_config():
    return {
        "name": "Test",
        "threat_to_tier": {"benign": 0, "unknown": 1, "suspicious": 3, "hostile": 5},
        "max_authorized_tier": 5,
        "standing_authorized_up_to": 2,
        "immutable_prohibitions": ["kinetic_intercept"],
    }


async def test_list_requires_auth(client):
    r = await client.get("/policy/list")
    assert r.status_code == 401


async def test_list_returns_seeded_policies(client, admin_headers):
    r = await client.get("/policy/list", headers=admin_headers)
    assert r.status_code == 200
    names = [p["name"] for p in r.json()["policies"]]
    # The 4 seeded built-ins must be present
    assert "critical_infrastructure" in names
    assert "border_security" in names
    assert "conservation" in names
    assert "sar" in names


async def test_get_policy_by_name(client, admin_headers):
    r = await client.get("/policy/critical_infrastructure", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["config"]["max_authorized_tier"] == 5


async def test_get_unknown_policy_returns_404(client, admin_headers):
    r = await client.get("/policy/not_a_policy", headers=admin_headers)
    assert r.status_code == 404


async def test_create_policy(client, admin_headers):
    name = f"test_{uuid.uuid4().hex[:6]}"
    r = await client.post(
        "/policy",
        json={"name": name, "display_name": "Test Policy", "config": _valid_config()},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == name
    assert r.json()["current_version"] == 1

    # Clean up
    # (We do not expose DELETE, so this is the closest we can get in-test.
    #  Production code would have an admin cleanup path.)


async def test_create_duplicate_policy_fails(client, admin_headers):
    name = f"test_{uuid.uuid4().hex[:6]}"
    payload = {"name": name, "display_name": "X", "config": _valid_config()}
    r1 = await client.post("/policy", json=payload, headers=admin_headers)
    assert r1.status_code == 200
    r2 = await client.post("/policy", json=payload, headers=admin_headers)
    assert r2.status_code == 400
    assert "already exists" in r2.json()["detail"].lower()


async def test_update_creates_new_version(client, admin_headers):
    name = f"test_{uuid.uuid4().hex[:6]}"
    await client.post(
        "/policy",
        json={"name": name, "display_name": "X", "config": _valid_config()},
        headers=admin_headers,
    )
    # Update
    new_config = _valid_config()
    new_config["max_authorized_tier"] = 7
    r = await client.put(
        f"/policy/{name}",
        json={"config": new_config, "reason": "Raise ceiling"},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert r.json()["current_version"] == 2

    # History has 2 versions
    r = await client.get(f"/policy/{name}/versions", headers=admin_headers)
    versions = r.json()["versions"]
    assert len(versions) == 2

    # v1 still shows the old ceiling
    r = await client.get(f"/policy/{name}/versions/1", headers=admin_headers)
    assert r.json()["config"]["max_authorized_tier"] == 5


async def test_update_requires_reason(client, admin_headers):
    name = f"test_{uuid.uuid4().hex[:6]}"
    await client.post(
        "/policy",
        json={"name": name, "display_name": "X", "config": _valid_config()},
        headers=admin_headers,
    )
    r = await client.put(
        f"/policy/{name}",
        json={"config": _valid_config(), "reason": "  "},   # blank reason
        headers=admin_headers,
    )
    # Pydantic min_length=3 rejects before the service
    assert r.status_code == 422


async def test_invalid_config_rejected(client, admin_headers):
    name = f"test_{uuid.uuid4().hex[:6]}"
    bad = _valid_config()
    bad["threat_to_tier"]["benign"] = 99
    r = await client.post(
        "/policy",
        json={"name": name, "display_name": "X", "config": bad},
        headers=admin_headers,
    )
    assert r.status_code == 400


async def test_operator_cannot_create_policy(client, operator_headers):
    name = f"test_{uuid.uuid4().hex[:6]}"
    r = await client.post(
        "/policy",
        json={"name": name, "display_name": "X", "config": _valid_config()},
        headers=operator_headers,
    )
    assert r.status_code == 403

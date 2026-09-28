import uuid
import pytest


pytestmark = pytest.mark.asyncio


async def test_create_vehicle(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"v_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "vehicle_id" in body
    assert body["status"] == "idle"
    assert "mavlink" in body


async def test_list_vehicles(client, admin_headers):
    # Create two
    ids = []
    for i in range(2):
        r = await client.post(
            "/sim/vehicles",
            json={"name": f"list_{uuid.uuid4().hex[:6]}"},
            headers=admin_headers,
        )
        ids.append(r.json()["vehicle_id"])

    r = await client.get("/sim/vehicles", headers=admin_headers)
    assert r.status_code == 200
    listed = r.json()["vehicles"]
    for vid in ids:
        assert vid in listed


async def test_telemetry_includes_global_coordinates(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"tel_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    vid = r.json()["vehicle_id"]

    r = await client.get(f"/sim/vehicles/{vid}/telemetry", headers=admin_headers)
    assert r.status_code == 200
    t = r.json()
    assert "position" in t
    assert "true_position" in t
    assert "global" in t
    assert "lat" in t["global"] and "lng" in t["global"]
    assert "estimation_error_m" in t


async def test_delete_vehicle(client, admin_headers):
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"del_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    vid = r.json()["vehicle_id"]

    r = await client.delete(f"/sim/vehicles/{vid}", headers=admin_headers)
    assert r.status_code == 200

    r = await client.get(f"/sim/vehicles/{vid}/telemetry", headers=admin_headers)
    assert r.status_code == 404


async def test_persistence_roundtrip(client, admin_headers):
    """Create a vehicle, clear in-memory, reload from DB."""
    r = await client.post(
        "/sim/vehicles",
        json={"name": f"persist_{uuid.uuid4().hex[:6]}"},
        headers=admin_headers,
    )
    vid = r.json()["vehicle_id"]

    from backend.services.simulation_service import simulation_manager

    # Clear in-memory (simulates backend restart)
    simulation_manager.vehicles.clear()

    # Rehydrate from DB
    count = simulation_manager.load_from_db()
    assert count >= 1
    assert vid in simulation_manager.vehicles

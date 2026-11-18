"""Per-vehicle assignment gate.

A multi-vehicle mission must not be accepted when a secondary airframe is
failed or below the vehicle battery floor. The original code checked only
the first vehicle.
"""
import pytest
from fastapi import HTTPException

from backend.services.simulation_service import simulation_manager
from src.simulation.vehicle import VehicleSimulator


def _register(vid: str, battery: float = 100.0, status: str = "idle"):
    v = VehicleSimulator(vid, home=(0.0, 0.0, 0.0), name=vid)
    v.battery = battery
    v.status = status
    simulation_manager.vehicles[vid] = v
    return v


def test_helper_rejects_low_battery_secondary_vehicle():
    from backend.routes.missions_new import _assigned_vehicle_telemetry

    _register("gate-low", battery=10.0)
    with pytest.raises(HTTPException) as exc:
        _assigned_vehicle_telemetry("gate-low")
    assert exc.value.status_code == 422
    assert exc.value.detail["vehicle_id"] == "gate-low"
    assert exc.value.detail["current_battery_pct"] == 10.0


def test_helper_rejects_failed_secondary_vehicle():
    from backend.routes.missions_new import _assigned_vehicle_telemetry

    _register("gate-failed", status="failed")
    with pytest.raises(HTTPException) as exc:
        _assigned_vehicle_telemetry("gate-failed")
    assert exc.value.status_code == 422
    assert exc.value.detail["vehicle_id"] == "gate-failed"


def test_helper_rejects_unknown_vehicle():
    from backend.routes.missions_new import _assigned_vehicle_telemetry

    with pytest.raises(HTTPException) as exc:
        _assigned_vehicle_telemetry("gate-missing")
    assert exc.value.status_code == 404


async def test_create_mission_rejects_low_battery_second_vehicle(client, admin_token):
    _register("gate-primary", battery=90.0)
    _register("gate-secondary", battery=5.0)

    r = await client.post(
        "/missions",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "name": "Multi-vehicle gate",
            "objective": "Inspect a point 30 meters north",
            "mission_type": "custom",
            "parameters": {"altitude": 10, "hover_seconds": 1},
            "vehicle_ids": ["gate-primary", "gate-secondary"],
            "use_llm": False,
        },
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["vehicle_id"] == "gate-secondary"
    assert "battery" in detail["message"].lower()

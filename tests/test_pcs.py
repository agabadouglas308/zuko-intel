import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from src.mce.htn.mission_planner import MissionHTNPlanner
from src.mce.pcs.mission_pcs import MissionPCS


@pytest.fixture
def planner():
    return MissionHTNPlanner()


@pytest.fixture
def pcs():
    return MissionPCS()


@pytest.fixture
def telemetry():
    return {
        "battery": 95.0,
        "home": [0, 0, 0],
        "position": {"x": 0, "y": 0, "z": 0},
        "gps_ok": True,
        "motor_ok": True,
    }


@pytest.fixture
def constraints():
    return {
        "max_altitude": 120.0,
        "geofence": {"min_x": -100, "max_x": 100, "min_y": -100, "max_y": 100},
        "min_battery_reserve_pct": 20.0,
        "battery_capacity_wh": 100.0,
    }


def test_pcs_accepts_valid_plan(planner, pcs, telemetry, constraints):
    plan = planner.plan(
        "inspect", "test",
        {"target": {"x": 30, "y": 20, "z": 0}, "cruise_alt": 20, "inspect_alt": 8, "hover_seconds": 5},
    )
    result = pcs.validate_plan(plan, constraints, telemetry)
    assert result["valid"] is True
    assert result["violations"] == []
    assert result["battery_margin_pct"] > 0


def test_pcs_rejects_altitude_violation(planner, pcs, telemetry, constraints):
    constraints["max_altitude"] = 15.0
    plan = planner.plan(
        "patrol", "test",
        {"waypoints": [{"x": 10, "y": 10, "z": 50}], "cruise_alt": 50},
    )
    result = pcs.validate_plan(plan, constraints, telemetry)
    assert result["valid"] is False
    assert any("altitude" in v.lower() for v in result["violations"])


def test_pcs_rejects_geofence_violation(planner, pcs, telemetry, constraints):
    plan = planner.plan(
        "inspect", "far away",
        {"target": {"x": 500, "y": 0, "z": 0}, "cruise_alt": 20},
    )
    result = pcs.validate_plan(plan, constraints, telemetry)
    assert result["valid"] is False
    assert any("geofence" in v.lower() for v in result["violations"])


def test_pcs_rejects_low_battery(planner, pcs, constraints):
    telemetry = {
        "battery": 5.0,
        "home": [0, 0, 0],
        "position": {"x": 0, "y": 0, "z": 0},
        "gps_ok": True,
        "motor_ok": True,
    }
    plan = planner.plan(
        "search", "big search",
        {"center": {"x": 0, "y": 0}, "width": 200, "height": 200, "spacing": 20, "cruise_alt": 30},
    )
    result = pcs.validate_plan(plan, constraints, telemetry)
    assert result["valid"] is False
    assert any("battery" in v.lower() for v in result["violations"])


def test_pcs_rejects_gps_failure(planner, pcs, constraints):
    telemetry = {
        "battery": 95.0,
        "home": [0, 0, 0],
        "position": {"x": 0, "y": 0, "z": 0},
        "gps_ok": False,
        "motor_ok": True,
    }
    plan = planner.plan("inspect", "test", {"target": {"x": 10, "y": 10, "z": 0}})
    result = pcs.validate_plan(plan, constraints, telemetry)
    assert result["valid"] is False
    assert any("gps" in v.lower() for v in result["violations"])


def test_pcs_in_flight_detects_low_margin(planner, pcs, constraints):
    telemetry = {
        "battery": 25.0,
        "home": [0, 0, 0],
        "position": {"x": 0, "y": 0, "z": 20},
        "gps_ok": True,
        "motor_ok": True,
    }
    remaining = planner.plan(
        "patrol", "long",
        {"waypoints": [{"x": 50, "y": 50, "z": 20}] * 5, "cruise_alt": 20},
    )
    result = pcs.validate_in_flight(remaining, constraints, telemetry)
    assert result["valid"] is False
    assert any("margin" in v.lower() or "battery" in v.lower() for v in result["violations"])


def test_pcs_energy_model_scales_with_distance(planner, pcs, telemetry, constraints):
    near = planner.plan("inspect", "near", {"target": {"x": 10, "y": 10, "z": 0}, "cruise_alt": 20})
    far = planner.plan("inspect", "far", {"target": {"x": 80, "y": 80, "z": 0}, "cruise_alt": 20})
    near_result = pcs.validate_plan(near, constraints, telemetry)
    far_result = pcs.validate_plan(far, constraints, telemetry)
    assert far_result["estimated_energy_wh"] > near_result["estimated_energy_wh"]

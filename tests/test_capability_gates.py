"""
Tests for the capability validation gates in the PCS and Fleet Allocator.
"""
import pytest

from src.capability import preset
from src.mce.pcs.mission_pcs import MissionPCS
from src.mce.htn.mission_planner import MissionHTNPlanner
from backend.services.allocation_service import AllocationService


# ---------------------------------------------------------------------------
# PCS capability gate
# ---------------------------------------------------------------------------

@pytest.fixture
def pcs():
    return MissionPCS()


@pytest.fixture
def planner():
    return MissionHTNPlanner()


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
        "geofence": {"min_x": -500, "max_x": 500, "min_y": -500, "max_y": 500},
        "min_battery_reserve_pct": 20.0,
        "battery_capacity_wh": 100.0,
    }


def test_quadcopter_accepts_inspect_plan(pcs, planner, telemetry, constraints):
    plan = planner.plan(
        "inspect", "test",
        {"target": {"x": 30, "y": 30, "z": 0}, "cruise_alt": 20, "inspect_alt": 10},
    )
    quad = preset("quadcopter_small")
    result = pcs.validate_plan(plan, constraints, telemetry, capability_profile=quad)
    assert result["valid"] is True, result["violations"]


def test_fixed_wing_converts_hover_to_loiter(pcs, planner, telemetry, constraints):
    """
    A hover task on a fixed-wing is not a rejection; the translator
    gracefully substitutes a loiter. The PCS should accept the plan.
    This is the correct behavior: fixed-wings cannot stop in the air,
    so the mission engine adapts rather than refusing.
    """
    plan = planner.plan(
        "inspect", "test",
        {"target": {"x": 30, "y": 30, "z": 0}, "cruise_alt": 20, "inspect_alt": 10, "hover_seconds": 5},
    )
    fw = preset("fixed_wing_survey")
    result = pcs.validate_plan(plan, constraints, telemetry, capability_profile=fw)
    # Hover is converted to loiter, so the plan is valid.
    assert result["valid"] is True, result["violations"]


def test_fixed_wing_rejects_contain_task(pcs, telemetry, constraints):
    """
    A contain task requires hovering in place, which a fixed-wing
    genuinely cannot do. This must be rejected at plan time.
    """
    plan = [
        {"task_type": "takeoff", "parameters": {"altitude": 20}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 50, "y": 0, "z": 20}, "order_index": 1},
        {"task_type": "contain", "parameters": {"standoff_m": 15}, "order_index": 2},
        {"task_type": "rtl", "parameters": {}, "order_index": 3},
        {"task_type": "land", "parameters": {}, "order_index": 4},
    ]
    fw = preset("fixed_wing_survey")
    result = pcs.validate_plan(plan, constraints, telemetry, capability_profile=fw)
    assert result["valid"] is False
    assert any("contain" in v.lower() for v in result["violations"]), result["violations"]


def test_tower_rejects_navigate_task(pcs, planner, telemetry, constraints):
    plan = planner.plan(
        "patrol", "test",
        {"waypoints": [{"x": 50, "y": 0, "z": 20}], "cruise_alt": 20},
    )
    tower = preset("tower_sentry")
    result = pcs.validate_plan(plan, constraints, telemetry, capability_profile=tower)
    assert result["valid"] is False
    assert any("navigate" in v.lower() or "takeoff" in v.lower()
               for v in result["violations"]), result["violations"]


def test_rover_accepts_patrol_plan(pcs, planner, telemetry, constraints):
    # Patrol plan uses navigate/hover/RTL/land. Rover can navigate and stop,
    # but not hover or land. So we test that navigate-only plans work.
    plan = planner.plan(
        "waypoint_list", "test",
        {"waypoints": [{"x": 50, "y": 0, "z": 0}, {"x": 50, "y": 50, "z": 0}], "cruise_alt": 0},
    )
    # The generated plan will include takeoff, navigate, rtl, land.
    # A rover cannot take off or land (only stop). This should fail.
    rover = preset("rover_perimeter")
    result = pcs.validate_plan(plan, constraints, telemetry, capability_profile=rover)
    assert result["valid"] is False


def test_no_profile_means_no_capability_check(pcs, planner, telemetry, constraints):
    plan = planner.plan(
        "inspect", "test",
        {"target": {"x": 30, "y": 30, "z": 0}, "cruise_alt": 20, "inspect_alt": 10, "hover_seconds": 5},
    )
    # No capability profile -> capability gate is skipped
    result = pcs.validate_plan(plan, constraints, telemetry)
    # The physics are fine, so this should pass even though a fixed-wing
    # would have rejected it.
    assert result["valid"] is True, result["violations"]


# ---------------------------------------------------------------------------
# Fleet allocator capability gate
# ---------------------------------------------------------------------------

@pytest.fixture
def allocator():
    return AllocationService()


def test_allocator_rejects_task_for_tower(allocator):
    plan = [
        {"id": "t1", "task_type": "navigate", "order_index": 0,
         "parameters": {"x": 100, "y": 100, "z": 20}},
    ]
    vehicles = [
        {
            "id": "tower-1",
            "status": "idle",
            "battery": 100.0,
            "position": {"x": 0, "y": 0, "z": 0},
            "capabilities": {"mobility": "tower"},
        },
        {
            "id": "quad-1",
            "status": "idle",
            "battery": 100.0,
            "position": {"x": 0, "y": 0, "z": 0},
            "capabilities": {"mobility": "quadcopter", "can_hover": True, "has_altitude_control": True},
        },
    ]
    result = allocator.allocate(plan, vehicles, mission_type="patrol")
    # Tower should never be selected
    assert len(result["assignments"].get("tower-1", [])) == 0
    # Quad should be
    assert len(result["assignments"].get("quad-1", [])) == 1


def test_allocator_rejects_hover_for_rover(allocator):
    plan = [
        {"id": "h1", "task_type": "hover", "order_index": 0, "parameters": {"seconds": 5}},
    ]
    vehicles = [
        {
            "id": "rover-1",
            "status": "idle",
            "battery": 100.0,
            "position": {"x": 0, "y": 0, "z": 0},
            "capabilities": {"mobility": "rover"},
        },
    ]
    result = allocator.allocate(plan, vehicles, mission_type="patrol")
    # Rover cannot hover. Task is unassigned.
    assert result["unassigned"] == ["h1"]
    assert result["assignments"].get("rover-1", []) == []


def test_allocator_assigns_all_commands_to_quad(allocator):
    plan = [
        {"id": "takeoff", "task_type": "takeoff", "order_index": 0, "parameters": {"altitude": 20}},
        {"id": "nav", "task_type": "navigate", "order_index": 1, "parameters": {"x": 50, "y": 0, "z": 20}},
        {"id": "hover", "task_type": "hover", "order_index": 2, "parameters": {"seconds": 5}},
        {"id": "land", "task_type": "land", "order_index": 3, "parameters": {}},
    ]
    vehicles = [
        {
            "id": "quad-1",
            "status": "idle",
            "battery": 100.0,
            "position": {"x": 0, "y": 0, "z": 0},
            "capabilities": {"mobility": "quadcopter", "can_hover": True, "has_altitude_control": True},
        },
    ]
    result = allocator.allocate(plan, vehicles, mission_type="patrol")
    assigned_ids = [t["id"] for t in result["assignments"]["quad-1"]]
    assert "takeoff" in assigned_ids
    assert "nav" in assigned_ids
    assert "hover" in assigned_ids
    assert "land" in assigned_ids
    assert result["unassigned"] == []

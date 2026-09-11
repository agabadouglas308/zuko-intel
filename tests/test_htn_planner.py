import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from src.mce.htn.mission_planner import MissionHTNPlanner


@pytest.fixture
def planner():
    return MissionHTNPlanner()


def test_inspect_plan_shape(planner):
    plan = planner.plan(
        "inspect",
        "Inspect NW tower",
        {"target": {"x": 50, "y": 30, "z": 0}, "cruise_alt": 20, "inspect_alt": 8, "hover_seconds": 5},
    )
    task_types = [t["task_type"] for t in plan]
    assert task_types == ["takeoff", "navigate", "navigate", "hover", "navigate", "land"]
    assert len(plan) == 6
    # Every task must have an id, order_index, depends_on
    for t in plan:
        assert "id" in t
        assert "order_index" in t
        assert "depends_on" in t


def test_patrol_plan_loops_waypoints(planner):
    plan = planner.plan(
        "patrol",
        "Patrol the perimeter",
        {"waypoints": [{"x": 10, "y": 0}, {"x": 10, "y": 10}], "cruise_alt": 15, "loops": 2},
    )
    # takeoff + 4 navigates (2 wps x 2 loops) + rtl + land = 7
    assert len(plan) == 7
    assert plan[0]["task_type"] == "takeoff"
    assert plan[-1]["task_type"] == "land"


def test_search_plan_covers_grid(planner):
    plan = planner.plan(
        "search",
        "Search zone",
        {"center": {"x": 0, "y": 0}, "width": 60, "height": 40, "spacing": 20, "cruise_alt": 25},
    )
    # takeoff + navigate rows + rtl + land
    navigates = [t for t in plan if t["task_type"] == "navigate"]
    assert len(navigates) >= 4
    assert plan[0]["task_type"] == "takeoff"
    assert plan[-1]["task_type"] == "land"


def test_deliver_plan_pickup_and_dropoff(planner):
    plan = planner.plan(
        "deliver",
        "Deliver package",
        {"pickup": {"x": 20, "y": 0, "z": 10}, "dropoff": {"x": 20, "y": 40, "z": 10}, "hover_seconds": 3},
    )
    task_types = [t["task_type"] for t in plan]
    # takeoff, navigate, hover, navigate, hover, navigate, land = 7
    assert len(plan) == 7
    assert task_types.count("hover") == 2
    assert task_types[0] == "takeoff"
    assert task_types[-1] == "land"


def test_custom_plan_defaults_to_hover(planner):
    plan = planner.plan("custom", "Just hover", {"altitude": 5})
    task_types = [t["task_type"] for t in plan]
    assert task_types == ["takeoff", "hover", "land"]


def test_unknown_type_falls_back_to_custom(planner):
    plan = planner.plan("nonexistent_type", "? ", {})
    assert plan[0]["task_type"] == "takeoff"


def test_plan_is_deterministic(planner):
    """Same inputs produce the same structure (task types and order)."""
    args = ("inspect", "test", {"target": {"x": 1, "y": 2, "z": 3}})
    p1 = planner.plan(*args)
    p2 = planner.plan(*args)
    assert [t["task_type"] for t in p1] == [t["task_type"] for t in p2]
    assert [t["order_index"] for t in p1] == [t["order_index"] for t in p2]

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

def test_perimeter_plan_shape(planner):
    plan = planner.plan(
        "perimeter",
        "Perimeter sweep",
        {"polygon": [
            {"x": 100, "y": 0, "z": 25},
            {"x": 100, "y": 100, "z": 25},
            {"x": 0, "y": 100, "z": 25},
        ], "cruise_alt": 25, "loops": 1, "close_loop": True},
    )
    assert plan[0]["task_type"] == "takeoff"
    assert plan[-1]["task_type"] == "land"
    navigates = [t for t in plan if t["task_type"] == "navigate"]
    # 3 polygon vertices + 1 closure + 1 RTL = 5 navigates
    assert len(navigates) == 5


def test_perimeter_multiple_loops(planner):
    plan = planner.plan(
        "perimeter",
        "Two-loop perimeter",
        {"polygon": [
            {"x": 50, "y": 0},
            {"x": 50, "y": 50},
        ], "loops": 2, "close_loop": False, "cruise_alt": 20},
    )
    navigates = [t for t in plan if t["task_type"] == "navigate"]
    # 2 vertices * 2 loops + 1 RTL = 5
    assert len(navigates) == 5


def test_grid_scan_produces_alternating_sweeps(planner):
    plan = planner.plan(
        "grid_scan",
        "Dense grid",
        {"center": {"x": 0, "y": 0}, "width": 100, "height": 100,
         "spacing": 25, "overlap_pct": 0, "cruise_alt": 30, "sweep_axis": "x"},
    )
    navigates = [t for t in plan if t["task_type"] == "navigate"]
    # At least 4 rows * 2 endpoints = 8 navigates, plus RTL = 9
    assert len(navigates) >= 8
    assert plan[0]["task_type"] == "takeoff"
    assert plan[-1]["task_type"] == "land"


def test_grid_scan_overlap_reduces_spacing(planner):
    plan_no_overlap = planner.plan(
        "grid_scan",
        "No overlap",
        {"center": {"x": 0, "y": 0}, "width": 100, "height": 100,
         "spacing": 20, "overlap_pct": 0, "cruise_alt": 30},
    )
    plan_overlap = planner.plan(
        "grid_scan",
        "With overlap",
        {"center": {"x": 0, "y": 0}, "width": 100, "height": 100,
         "spacing": 20, "overlap_pct": 50, "cruise_alt": 30},
    )
    # With overlap, spacing is smaller, so more rows, so more navigates
    assert len(plan_overlap) > len(plan_no_overlap)


def test_waypoint_list_preserves_order(planner):
    waypoints = [
        {"x": 10, "y": 0, "z": 20},
        {"x": 10, "y": 10, "z": 25},
        {"x": 0, "y": 10, "z": 30},
    ]
    plan = planner.plan(
        "waypoint_list",
        "Operator-supplied",
        {"waypoints": waypoints, "cruise_alt": 20},
    )
    navigates = [t for t in plan if t["task_type"] == "navigate"]
    # 3 user waypoints + 1 RTL = 4 navigates
    assert len(navigates) == 4
    # Verify the first three navigate to the supplied coordinates in order
    assert navigates[0]["parameters"]["x"] == 10
    assert navigates[0]["parameters"]["y"] == 0
    assert navigates[1]["parameters"]["x"] == 10
    assert navigates[1]["parameters"]["y"] == 10
    assert navigates[2]["parameters"]["x"] == 0
    assert navigates[2]["parameters"]["y"] == 10


def test_survey_includes_hover_at_each_grid_point(planner):
    plan = planner.plan(
        "survey",
        "Aerial survey",
        {"center": {"x": 0, "y": 0}, "width": 60, "height": 60,
         "spacing": 20, "cruise_alt": 30, "capture_alt": 15, "hover_seconds": 3},
    )
    hovers = [t for t in plan if t["task_type"] == "hover"]
    # At least 4 grid points -> at least 4 hovers
    assert len(hovers) >= 4
    # Verify hover duration
    for h in hovers:
        assert h["parameters"]["seconds"] == 3
    assert plan[0]["task_type"] == "takeoff"
    assert plan[-1]["task_type"] == "land"


def test_unknown_type_still_falls_back(planner):
    plan = planner.plan("not_a_real_type", "fallback", {})
    assert plan[0]["task_type"] == "takeoff"
    assert plan[-1]["task_type"] == "land"


def test_perimeter_with_empty_polygon_falls_back(planner):
    plan = planner.plan("perimeter", "empty", {"polygon": []})
    # Falls back to _plan_custom -> takeoff, hover, land
    types = [t["task_type"] for t in plan]
    assert types == ["takeoff", "hover", "land"]

def test_response_plan_shape(planner):
    plan = planner.plan(
        "response",
        "Respond to intrusion",
        {
            "response_action": "warn",
            "target": {"x": 100, "y": 50, "z": 0},
            "standoff_m": 25,
            "loiter_seconds": 15,
            "cruise_alt": 25,
            "approach_heading_deg": 0,
        },
    )
    types = [t["task_type"] for t in plan]
    assert types == ["takeoff", "navigate", "navigate", "hover", "navigate", "land"]
    assert len(plan) == 6


def test_response_plan_standoff_placement(planner):
    plan = planner.plan(
        "response",
        "Standoff",
        {
            "target": {"x": 100, "y": 100, "z": 0},
            "standoff_m": 30,
            "approach_heading_deg": 0,   # north
            "cruise_alt": 20,
            "loiter_seconds": 10,
        },
    )
    # First navigate is to (sx, sy) at cruise_alt
    first_nav = [t for t in plan if t["task_type"] == "navigate"][0]
    # heading 0 = north; sx = tx + 30*sin(0) = 100, sy = ty + 30*cos(0) = 130
    assert abs(first_nav["parameters"]["x"] - 100.0) < 0.01
    assert abs(first_nav["parameters"]["y"] - 130.0) < 0.01


def test_response_plan_loiter_duration(planner):
    plan = planner.plan(
        "response",
        "Loiter",
        {
            "target": {"x": 0, "y": 0, "z": 0},
            "standoff_m": 20,
            "loiter_seconds": 45,
            "cruise_alt": 20,
        },
    )
    hover = [t for t in plan if t["task_type"] == "hover"][0]
    assert hover["parameters"]["seconds"] == 45


def test_response_plan_all_actions(planner):
    for action in ("observe", "follow", "warn", "contain"):
        plan = planner.plan(
            "response",
            f"{action} test",
            {
                "response_action": action,
                "target": {"x": 50, "y": 50, "z": 0},
                "standoff_m": 25,
                "loiter_seconds": 10,
                "cruise_alt": 20,
            },
        )
        types = [t["task_type"] for t in plan]
        assert types == ["takeoff", "navigate", "navigate", "hover", "navigate", "land"]

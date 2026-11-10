"""
Regression tests for multi-vehicle grid and patrol mission split.

Vehicles are registered in simulation_manager so _split_plan actually
reaches the routing check (otherwise the empty vehicle_snapshots
fallback fires and bypasses routing).
"""
import pytest

from backend.services.mce_service import MCEService
from backend.services.simulation_service import simulation_manager
from src.fleet import DeconflictionEngine
from src.simulation.vehicle import VehicleSimulator


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _register_vehicles(n):
    """Register n fake quadcopters in simulation_manager and return their IDs."""
    ids = []
    for i in range(n):
        vid = f"test-v{i}"
        v = VehicleSimulator(vid, home=(0.0, 0.0, 0.0), name=vid)
        simulation_manager.vehicles[vid] = v
        ids.append(vid)
    return ids


def _unregister_vehicles(ids):
    for vid in ids:
        simulation_manager.vehicles.pop(vid, None)


def _make_survey_plan(points):
    tasks = [{"id": "tk", "order_index": 0, "task_type": "takeoff",
              "parameters": {"altitude": 30}, "depends_on": []}]
    idx = 1
    for x, y in points:
        tasks.append({"id": f"nav-cruise-{idx}", "order_index": idx,
                      "task_type": "navigate",
                      "parameters": {"x": x, "y": y, "z": 30},
                      "depends_on": []}); idx += 1
        tasks.append({"id": f"nav-descend-{idx}", "order_index": idx,
                      "task_type": "navigate",
                      "parameters": {"x": x, "y": y, "z": 15},
                      "depends_on": []}); idx += 1
        tasks.append({"id": f"hover-{idx}", "order_index": idx,
                      "task_type": "hover",
                      "parameters": {"seconds": 3},
                      "depends_on": []}); idx += 1
        tasks.append({"id": f"nav-climb-{idx}", "order_index": idx,
                      "task_type": "navigate",
                      "parameters": {"x": x, "y": y, "z": 30},
                      "depends_on": []}); idx += 1
    tasks.append({"id": "rtl", "order_index": idx, "task_type": "navigate",
                  "parameters": {"x": 0, "y": 0, "z": 30},
                  "depends_on": []}); idx += 1
    tasks.append({"id": "land", "order_index": idx, "task_type": "land",
                  "parameters": {}, "depends_on": []})
    return tasks


def _make_patrol_plan(waypoints, loops=1):
    tasks = [{"id": "tk", "order_index": 0, "task_type": "takeoff",
              "parameters": {"altitude": 20}, "depends_on": []}]
    idx = 1
    for _ in range(loops):
        for x, y in waypoints:
            tasks.append({"id": f"nav-{idx}", "order_index": idx,
                          "task_type": "navigate",
                          "parameters": {"x": x, "y": y, "z": 20},
                          "depends_on": []}); idx += 1
    tasks.append({"id": "rtl", "order_index": idx, "task_type": "navigate",
                  "parameters": {"x": 0, "y": 0, "z": 20},
                  "depends_on": []}); idx += 1
    tasks.append({"id": "land", "order_index": idx, "task_type": "land",
                  "parameters": {}, "depends_on": []})
    return tasks


def _make_vehicles(n):
    return [
        {"id": f"v{i}", "status": "idle", "battery": 100.0,
         "position": {"x": 0, "y": 0, "z": 0},
         "capabilities": {"mobility": "quadcopter"}}
        for i in range(n)
    ]


GRID_POINTS_8 = [
    (-30, -30), (30, -30),
    (30, -10), (-30, -10),
    (-30, 10), (30, 10),
    (30, 30), (-30, 30),
]


# ---------------------------------------------------------------------------
# Grid tests (call _split_grid_contiguous directly — do not need registration)
# ---------------------------------------------------------------------------

def test_grid_split_no_deconfliction_conflicts():
    svc = MCEService(api_base="http://test")
    plan = _make_survey_plan(GRID_POINTS_8)
    middle = [t for t in plan if t["task_type"] not in ("takeoff", "land")]
    vehicles = _make_vehicles(5)
    buckets = svc._split_grid_contiguous(middle, vehicles, cruise_alt=30)
    for v in vehicles:
        assert buckets[v["id"]], f"{v['id']} has empty plan"
    engine = DeconflictionEngine()
    conflicts = engine.check_plans({vid: t for vid, t in buckets.items() if t})
    assert conflicts == [], f"Unexpected conflicts: {conflicts}"


def test_grid_split_bundles_stay_together():
    svc = MCEService(api_base="http://test")
    plan = _make_survey_plan(GRID_POINTS_8)
    middle = [t for t in plan if t["task_type"] not in ("takeoff", "land")]
    vehicles = _make_vehicles(3)
    buckets = svc._split_grid_contiguous(middle, vehicles, cruise_alt=30)
    bundles = svc._bundle_tasks_by_xy(middle)
    for bundle in bundles:
        bundle_ids = {t["id"] for t in bundle}
        is_rtl = (len(bundle) == 1
                  and bundle[0].get("task_type") == "navigate"
                  and bundle[0].get("parameters", {}).get("x") == 0
                  and bundle[0].get("parameters", {}).get("y") == 0)
        if is_rtl:
            continue
        owners = [vid for vid, tasks in buckets.items()
                  if bundle_ids.issubset({t["id"] for t in tasks})]
        assert len(owners) == 1, f"Bundle split across {len(owners)} vehicles"


def test_grid_split_auto_takeoff_land_unique_order_index():
    svc = MCEService(api_base="http://test")
    plan = _make_survey_plan(GRID_POINTS_8)
    middle = [t for t in plan if t["task_type"] not in ("takeoff", "land")]
    vehicles = _make_vehicles(5)
    buckets = svc._split_grid_contiguous(middle, vehicles, cruise_alt=30)
    seen_takeoff, seen_land = set(), set()
    for vid, tasks in buckets.items():
        for t in tasks:
            if t["task_type"] == "takeoff":
                assert t["order_index"] not in seen_takeoff
                seen_takeoff.add(t["order_index"])
            elif t["task_type"] == "land":
                assert t["order_index"] not in seen_land
                seen_land.add(t["order_index"])
    assert len(seen_takeoff) == 5
    assert len(seen_land) == 5


def test_grid_split_reproduces_original_user_scenario():
    svc = MCEService(api_base="http://test")
    plan = _make_survey_plan(GRID_POINTS_8)
    middle = [t for t in plan if t["task_type"] not in ("takeoff", "land")]
    vehicles = _make_vehicles(5)
    buckets = svc._split_grid_contiguous(middle, vehicles, cruise_alt=30)
    engine = DeconflictionEngine()
    summary = engine.summarise(
        engine.check_plans({vid: t for vid, t in buckets.items() if t})
    )
    assert summary["count"] == 0


# ---------------------------------------------------------------------------
# Patrol tests — MUST register vehicles so routing check is reached
# ---------------------------------------------------------------------------

def test_patrol_5_vehicle_loops_1_no_conflicts():
    ids = _register_vehicles(5)
    try:
        svc = MCEService(api_base="http://test")
        plan = _make_patrol_plan([(30, 0), (30, 30), (0, 30)], loops=1)
        buckets = svc._split_plan(plan, ids, mission_type="patrol")
        engine = DeconflictionEngine()
        summary = engine.summarise(
            engine.check_plans({vid: t for vid, t in buckets.items() if t})
        )
        assert summary["count"] == 0, f"Conflicts: {summary['items']}"
    finally:
        _unregister_vehicles(ids)


def test_patrol_5_vehicle_loops_2_no_conflicts():
    ids = _register_vehicles(5)
    try:
        svc = MCEService(api_base="http://test")
        plan = _make_patrol_plan([(30, 0), (30, 30), (0, 30)], loops=2)
        buckets = svc._split_plan(plan, ids, mission_type="patrol")
        engine = DeconflictionEngine()
        summary = engine.summarise(
            engine.check_plans({vid: t for vid, t in buckets.items() if t})
        )
        assert summary["count"] == 0, f"Conflicts: {summary['items']}"
    finally:
        _unregister_vehicles(ids)


def test_patrol_5_vehicle_no_duplicate_positions():
    ids = _register_vehicles(5)
    try:
        svc = MCEService(api_base="http://test")
        plan = _make_patrol_plan([(30, 0), (30, 30), (0, 30), (0, 0)], loops=2)
        buckets = svc._split_plan(plan, ids, mission_type="patrol")
        seen = {}
        for vid, tasks in buckets.items():
            for t in tasks:
                if t["task_type"] != "navigate":
                    continue
                p = t.get("parameters", {}) or {}
                pos = (p.get("x"), p.get("y"))
                if pos == (0, 0):
                    continue
                assert pos not in seen, (
                    f"Position {pos} assigned to both {seen[pos]} and {vid}"
                )
                seen[pos] = vid
    finally:
        _unregister_vehicles(ids)


def test_patrol_5_vehicle_routing_reaches_grid_split():
    """Prove the routing check actually fires for patrol."""
    ids = _register_vehicles(5)
    try:
        svc = MCEService(api_base="http://test")
        called = {"grid": 0}
        original = svc._split_grid_contiguous
        def tracked(*a, **k):
            called["grid"] += 1
            return original(*a, **k)
        svc._split_grid_contiguous = tracked
        plan = _make_patrol_plan([(30, 0), (30, 30), (0, 30)], loops=1)
        svc._split_plan(plan, ids, mission_type="patrol")
        assert called["grid"] == 1, (
            f"_split_grid_contiguous was called {called['grid']} times "
            f"(expected 1). Routing for 'patrol' is not active."
        )
    finally:
        _unregister_vehicles(ids)


def test_patrol_single_vehicle_unchanged():
    svc = MCEService(api_base="http://test")
    plan = _make_patrol_plan([(30, 0), (30, 30)], loops=1)
    result = svc._split_plan(plan, ["only-one"], mission_type="patrol")
    assert result["only-one"] == sorted(plan, key=lambda t: t["order_index"])

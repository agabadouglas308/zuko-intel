import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from backend.services.allocation_service import AllocationService


@pytest.fixture
def alloc():
    return AllocationService()


def _task(tid, ttype, order, **params):
    return {"id": tid, "task_type": ttype, "order_index": order, "parameters": params}


def _vehicle(vid, x=0, y=0, battery=100, mtypes=None):
    return {
        "id": vid,
        "status": "idle",
        "battery": battery,
        "position": {"x": x, "y": y, "z": 0},
        "capabilities": {"mission_types": mtypes or ["inspect", "patrol", "search"]},
    }


def test_single_vehicle_gets_all_tasks(alloc):
    plan = [
        _task("n1", "navigate", 0, x=50, y=50, z=20),
        _task("n2", "navigate", 1, x=100, y=0, z=20),
    ]
    vehicles = [_vehicle("v1")]
    r = alloc.allocate(plan, vehicles, mission_type="patrol")
    assert len(r["assignments"]["v1"]) == 2
    assert r["unassigned"] == []


def test_nearest_vehicle_gets_task(alloc):
    plan = [_task("n1", "navigate", 0, x=200, y=0, z=20)]
    # v_near is 10m away, v_far is 500m away
    vehicles = [
        _vehicle("v_far", x=-300, y=0),
        _vehicle("v_near", x=190, y=0),
    ]
    r = alloc.allocate(plan, vehicles, mission_type="patrol")
    assert r["assignments"]["v_near"] != []
    assert r["assignments"]["v_far"] == []


def test_low_battery_vehicle_is_rejected(alloc):
    plan = [_task("n1", "navigate", 0, x=50, y=0, z=20)]
    vehicles = [
        _vehicle("v_low", battery=10),   # below 15% reserve — hard reject
        _vehicle("v_ok", battery=80),
    ]
    r = alloc.allocate(plan, vehicles, mission_type="patrol")
    assert r["assignments"]["v_ok"] != []
    assert r["assignments"].get("v_low", []) == []
    assert any(rj["vehicle_id"] == "v_low" for rj in r["rejected"])


def test_capability_mismatch_rejects(alloc):
    plan = [_task("n1", "navigate", 0, x=50, y=0, z=20)]
    vehicles = [
        _vehicle("v_inspect_only", mtypes=["inspect"]),
        _vehicle("v_search", mtypes=["search"]),
    ]
    r = alloc.allocate(plan, vehicles, mission_type="search")
    assert r["assignments"]["v_search"] != []
    assert r["assignments"].get("v_inspect_only", []) == []


def test_load_balances_across_vehicles(alloc):
    plan = [
        _task(f"n{i}", "navigate", i, x=50, y=0, z=20)
        for i in range(6)
    ]
    # Both vehicles at origin, equal capabilities — should split roughly evenly
    vehicles = [_vehicle("v1"), _vehicle("v2")]
    r = alloc.allocate(plan, vehicles, mission_type="patrol")
    counts = {vid: len(tasks) for vid, tasks in r["assignments"].items()}
    # Both vehicles should have at least 1 task (with load balancing)
    assert counts.get("v1", 0) > 0
    assert counts.get("v2", 0) > 0
    assert sum(counts.values()) == 6


def test_unassigned_when_no_eligible_vehicle(alloc):
    plan = [_task("n1", "navigate", 0, x=50, y=0, z=20)]
    vehicles = [_vehicle("v1", battery=5)]  # all below reserve
    r = alloc.allocate(plan, vehicles, mission_type="patrol")
    assert r["unassigned"] == ["n1"]
    assert all(len(tasks) == 0 for tasks in r["assignments"].values())


def test_battery_feasibility_blocks_far_mission(alloc):
    # Vehicle with exactly enough battery to take off but not reach a far point
    plan = [_task("n1", "navigate", 0, x=5000, y=0, z=20)]
    vehicles = [_vehicle("v1", battery=20, x=0, y=0)]
    r = alloc.allocate(plan, vehicles, mission_type="search")
    # Should be unassigned — the task is 5 km away with only 20% battery
    assert r["unassigned"] == ["n1"]


def test_scores_dict_includes_all_vehicles(alloc):
    plan = [_task("n1", "navigate", 0, x=10, y=0, z=20)]
    vehicles = [_vehicle("v1"), _vehicle("v2")]
    r = alloc.allocate(plan, vehicles, mission_type="patrol")
    assert "n1" in r["scores"]
    assert "v1" in r["scores"]["n1"]
    assert "v2" in r["scores"]["n1"]

"""
Phase 8 — Fleet model + Deconfliction engine tests.
"""
import pytest

from src.fleet import (
    Fleet,
    FleetMember,
    FleetRole,
    DeconflictionEngine,
    Conflict,
    FleetRegistry,
)


# ---------------------------------------------------------------------------
# FleetRole / FleetMember
# ---------------------------------------------------------------------------

def test_fleet_role_values():
    assert FleetRole.LEADER.value == "leader"
    assert FleetRole.FOLLOWER.value == "follower"
    assert FleetRole.SENSOR.value == "sensor"
    assert FleetRole.RELAY.value == "relay"
    assert FleetRole.EFFECTOR.value == "effector"


def test_fleet_member_roundtrip():
    m = FleetMember(vehicle_id="v1", role="leader", metadata={"note": "x"})
    d = m.to_dict()
    m2 = FleetMember.from_dict(d)
    assert m2.vehicle_id == "v1"
    assert m2.role == "leader"
    assert m2.metadata["note"] == "x"


# ---------------------------------------------------------------------------
# Fleet
# ---------------------------------------------------------------------------

def test_fleet_add_member():
    f = Fleet(name="Alpha")
    f.add_member("v1", FleetRole.FOLLOWER.value)
    f.add_member("v2", FleetRole.LEADER.value)
    assert len(f.members) == 2
    assert f.get_leader().vehicle_id == "v2"


def test_fleet_only_one_leader():
    f = Fleet(name="Alpha")
    f.add_member("v1", FleetRole.LEADER.value)
    with pytest.raises(ValueError):
        f.add_member("v2", FleetRole.LEADER.value)


def test_fleet_set_role_demotes_old_leader():
    f = Fleet(name="Alpha")
    f.add_member("v1", FleetRole.LEADER.value)
    f.add_member("v2", FleetRole.FOLLOWER.value)
    f.set_role("v2", FleetRole.LEADER.value)
    assert f.get_leader().vehicle_id == "v2"
    # v1 should have been demoted to follower
    v1 = f.get_member("v1")
    assert v1.role == FleetRole.FOLLOWER.value


def test_fleet_no_duplicate_members():
    f = Fleet()
    f.add_member("v1")
    with pytest.raises(ValueError):
        f.add_member("v1")


def test_fleet_remove_member():
    f = Fleet()
    f.add_member("v1")
    f.add_member("v2")
    assert f.remove_member("v1") is True
    assert len(f.members) == 1
    assert f.remove_member("missing") is False


def test_fleet_get_members_by_role():
    f = Fleet()
    f.add_member("leader", FleetRole.LEADER.value)
    f.add_member("f1", FleetRole.FOLLOWER.value)
    f.add_member("f2", FleetRole.FOLLOWER.value)
    f.add_member("s1", FleetRole.SENSOR.value)
    assert len(f.get_followers()) == 2
    assert len(f.get_members_by_role("sensor")) == 1
    assert len(f.get_effectors()) == 0


def test_fleet_roundtrip():
    f = Fleet(name="Bravo")
    f.add_member("v1", FleetRole.LEADER.value)
    f.add_member("v2", FleetRole.FOLLOWER.value, {"station": "left"})
    d = f.to_dict()
    f2 = Fleet.from_dict(d)
    assert f2.name == "Bravo"
    assert len(f2.members) == 2
    assert f2.get_member("v2").metadata["station"] == "left"


# ---------------------------------------------------------------------------
# Deconfliction
# ---------------------------------------------------------------------------

def _nav(x, y, z=20):
    return {"task_type": "navigate", "parameters": {"x": x, "y": y, "z": z}}


def test_deconfliction_no_conflict():
    eng = DeconflictionEngine()
    plans = {
        "v1": [_nav(0, 0), _nav(100, 0), _nav(200, 0)],
        "v2": [_nav(0, 500), _nav(100, 500), _nav(200, 500)],
    }
    conflicts = eng.check_plans(plans)
    assert conflicts == []


def test_deconfliction_detects_spatial_collision():
    eng = DeconflictionEngine(min_separation_m=20.0)
    # Both vehicles navigate to (100, 100) at the same time window
    plans = {
        "v1": [_nav(100, 100)],
        "v2": [_nav(105, 100)],   # 5 m away
    }
    conflicts = eng.check_plans(plans)
    assert len(conflicts) >= 1
    c = conflicts[0]
    assert c.kind == "spatial"
    assert {c.vehicle_a, c.vehicle_b} == {"v1", "v2"}
    assert c.severity in ("warning", "critical")


def test_deconfliction_effector_envelope_is_larger():
    eng = DeconflictionEngine(
        min_separation_m=10.0,
        effector_envelope_m=100.0,
    )
    plans = {
        "v1": [{"task_type": "rf_jam", "parameters": {"standoff_m": 50}}],
        "v2": [{"task_type": "navigate", "parameters": {"x": 80, "y": 0, "z": 20}}],
    }
    # 80 m apart — beyond min_separation (10) but inside effector envelope (100)
    conflicts = eng.check_plans(plans)
    assert len(conflicts) == 1
    assert conflicts[0].kind == "effector_envelope"
    assert conflicts[0].severity == "critical"


def test_deconfliction_temporal_no_overlap():
    """
    Two vehicles visit the same location but at clearly separated
    time windows. The engine must NOT flag a conflict.
    """
    eng = DeconflictionEngine(min_separation_m=20.0)
    plans = {
        # v1: quick visit to (100,100), then hovers 5 s there → done by t≈22.7 s
        "v1": [
            {"task_type": "navigate",
             "parameters": {"x": 100, "y": 100, "z": 20}},
            {"task_type": "hover", "parameters": {"seconds": 5}},
        ],
        # v2: waits 120 s in place, THEN heads to (100,100)
        "v2": [
            {"task_type": "hover", "parameters": {"seconds": 120}},
            {"task_type": "navigate",
             "parameters": {"x": 100, "y": 100, "z": 20}},
        ],
    }
    conflicts = eng.check_plans(plans)
    # v1 is at (100,100) t=0..~22.7 s. v2 arrives at (100,100) at t≥120 s.
    # No temporal overlap → no conflict.
    assert conflicts == [], conflicts


def test_deconfliction_same_vehicle_no_conflict():
    eng = DeconflictionEngine(min_separation_m=100.0)
    plans = {
        "v1": [_nav(0, 0), _nav(1, 0), _nav(2, 0)],   # tight path
    }
    conflicts = eng.check_plans(plans)
    assert conflicts == []


def test_deconfliction_summary_format():
    conflicts = [
        Conflict(
            kind="spatial", vehicle_a="a", vehicle_b="b",
            task_a_id="t1", task_b_id="t2",
            t_start=0, t_end=1, distance_m=5.0, severity="critical",
        ),
        Conflict(
            kind="spatial", vehicle_a="a", vehicle_b="c",
            task_a_id="t3", task_b_id="t4",
            t_start=2, t_end=3, distance_m=9.0, severity="warning",
        ),
    ]
    s = DeconflictionEngine.summarise(conflicts)
    assert s["count"] == 2
    assert s["critical"] == 1
    assert s["warning"] == 1
    assert len(s["items"]) == 2


def test_deconfliction_summary_empty():
    s = DeconflictionEngine.summarise([])
    assert s["count"] == 0
    assert s["critical"] == 0
    assert s["items"] == []


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

def test_registry_register_get_unregister():
    reg = FleetRegistry()
    f = Fleet(name="Test")
    reg.register(f)
    assert reg.get(f.id) is f
    assert len(reg.all()) == 1
    assert reg.unregister(f.id) is True
    assert reg.get(f.id) is None


def test_registry_fleets_containing():
    reg = FleetRegistry()
    f1 = Fleet(name="A")
    f1.add_member("v1")
    f2 = Fleet(name="B")
    f2.add_member("v1")
    f2.add_member("v2")
    reg.register(f1)
    reg.register(f2)
    assert len(reg.fleets_containing("v1")) == 2
    assert len(reg.fleets_containing("v2")) == 1
    assert len(reg.fleets_containing("missing")) == 0


def test_registry_stats():
    reg = FleetRegistry()
    f = Fleet(name="A")
    f.add_member("v1")
    f.add_member("v2")
    reg.register(f)
    s = reg.stats()
    assert s["fleets"] == 1
    assert s["members_total"] == 2


def test_global_registry_importable():
    from src.fleet import fleet_registry
    assert fleet_registry is not None
    assert hasattr(fleet_registry, "register")

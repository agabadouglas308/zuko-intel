"""
Phase 8.3 — Swarm policy engine tests.
"""
import pytest

from src.fleet import (
    Fleet,
    FleetRole,
    SwarmPolicyEngine,
    PolicyAction,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _healthy(battery=80.0, x=0.0, y=0.0, z=20.0, status="flying"):
    return {
        "battery": battery,
        "status": status,
        "position": {"x": x, "y": y, "z": z},
    }


@pytest.fixture
def three_vehicle_fleet():
    f = Fleet(name="Alpha")
    f.add_member("leader-1", FleetRole.LEADER.value)
    f.add_member("follower-1", FleetRole.FOLLOWER.value)
    f.add_member("follower-2", FleetRole.FOLLOWER.value)
    return f


@pytest.fixture
def engine():
    return SwarmPolicyEngine(
        comms_timeout_s=5.0,
        relay_range_m=200.0,
        effector_freeze_radius_m=100.0,
        effector_freeze_window_s=30.0,
        promote_min_battery_pct=20.0,
    )


# ---------------------------------------------------------------------------
# Leader handoff
# ---------------------------------------------------------------------------

def test_no_action_when_leader_healthy(engine, three_vehicle_fleet):
    telemetry = {
        "leader-1": _healthy(90.0),
        "follower-1": _healthy(80.0),
        "follower-2": _healthy(70.0),
    }
    comms = {"leader-1": 100.0, "follower-1": 100.0, "follower-2": 100.0}
    actions = engine.evaluate(three_vehicle_fleet, telemetry, comms, now=100.0)
    assert actions == []


def test_promotes_follower_when_leader_comms_lost(engine, three_vehicle_fleet):
    telemetry = {
        "leader-1": _healthy(90.0),
        "follower-1": _healthy(80.0),
        "follower-2": _healthy(70.0),
    }
    # leader last seen 100s ago, others just now
    comms = {"leader-1": 0.0, "follower-1": 100.0, "follower-2": 100.0}
    actions = engine.evaluate(three_vehicle_fleet, telemetry, comms, now=100.0)
    kinds = [a.kind for a in actions]
    assert "promote_leader" in kinds
    # Highest-battery healthy follower should be picked
    promoted = [a for a in actions if a.kind == "promote_leader"][0]
    assert promoted.vehicle_id == "follower-1"


def test_promotes_highest_battery_follower(engine, three_vehicle_fleet):
    telemetry = {
        "leader-1": _healthy(10.0, status="failed"),
        "follower-1": _healthy(45.0),
        "follower-2": _healthy(85.0),
    }
    comms = {"leader-1": 100.0, "follower-1": 100.0, "follower-2": 100.0}
    actions = engine.evaluate(three_vehicle_fleet, telemetry, comms, now=100.0)
    promoted = [a for a in actions if a.kind == "promote_leader"]
    assert len(promoted) == 1
    assert promoted[0].vehicle_id == "follower-2"


def test_no_promotion_when_all_low_battery(engine, three_vehicle_fleet):
    telemetry = {
        "leader-1": _healthy(10.0, status="failed"),
        "follower-1": _healthy(15.0),   # below 20% threshold
        "follower-2": _healthy(10.0),
    }
    comms = {"leader-1": 100.0, "follower-1": 100.0, "follower-2": 100.0}
    actions = engine.evaluate(three_vehicle_fleet, telemetry, comms, now=100.0)
    assert [a for a in actions if a.kind == "promote_leader"] == []


def test_promotion_skipped_when_no_leader_and_no_candidates(engine):
    f = Fleet(name="Empty")
    actions = engine.evaluate(f, {}, {}, now=100.0)
    assert actions == []


# ---------------------------------------------------------------------------
# Relay reassignment
# ---------------------------------------------------------------------------

def test_relay_dispatched_for_lost_follower(engine):
    f = Fleet(name="Bravo")
    f.add_member("leader-1", FleetRole.LEADER.value)
    f.add_member("follower-1", FleetRole.FOLLOWER.value)
    f.add_member("lost-1", FleetRole.FOLLOWER.value)

    telemetry = {
        "leader-1": _healthy(90.0, x=0, y=0),
        "follower-1": _healthy(80.0, x=80, y=0),   # 100 m from lost-1
        "lost-1": _healthy(50.0, x=100, y=0),
    }
    comms = {
        "leader-1": 100.0,
        "follower-1": 100.0,
        "lost-1": 0.0,       # comms lost
    }
    actions = engine.evaluate(
        f, telemetry, comms, now=100.0,
        ground_origin={"x": 0.0, "y": 0.0},
    )
    relays = [a for a in actions if a.kind == "relay_position"]
    assert len(relays) == 1
    r = relays[0]
    # Midpoint between (0,0) and (100,0) is (50,0)
    assert r.parameters["x"] == 50.0
    assert r.parameters["y"] == 0.0
    assert r.parameters["for_vehicle"] == "lost-1"


def test_no_relay_when_no_ground_origin(engine):
    f = Fleet(name="Bravo")
    f.add_member("lost-1", FleetRole.FOLLOWER.value)

    telemetry = {"lost-1": _healthy(50.0, x=100, y=0)}
    comms = {"lost-1": 0.0}
    actions = engine.evaluate(f, telemetry, comms, now=100.0, ground_origin=None)
    assert [a for a in actions if a.kind == "relay_position"] == []


def test_no_relay_when_no_healthy_follower_in_range(engine):
    f = Fleet(name="Bravo")
    f.add_member("leader-1", FleetRole.LEADER.value)
    f.add_member("follower-1", FleetRole.FOLLOWER.value)
    f.add_member("lost-1", FleetRole.FOLLOWER.value)

    telemetry = {
        # Follower is 500 m away — beyond relay_range (200)
        "leader-1": _healthy(90.0, x=0, y=0),
        "follower-1": _healthy(80.0, x=500, y=0),
        "lost-1": _healthy(50.0, x=0, y=0),
    }
    comms = {"leader-1": 100.0, "follower-1": 100.0, "lost-1": 0.0}
    actions = engine.evaluate(
        f, telemetry, comms, now=100.0,
        ground_origin={"x": 0.0, "y": 0.0},
    )
    relays = [a for a in actions if a.kind == "relay_position"]
    assert relays == []


# ---------------------------------------------------------------------------
# Effector freeze
# ---------------------------------------------------------------------------

def test_effector_freeze_holds_nearby_vehicles(engine):
    f = Fleet(name="Charlie")
    f.add_member("shooter", FleetRole.EFFECTOR.value)
    f.add_member("bystander-1", FleetRole.FOLLOWER.value)
    f.add_member("bystander-2", FleetRole.FOLLOWER.value)
    f.add_member("far-away", FleetRole.FOLLOWER.value)

    telemetry = {
        "shooter": _healthy(90.0, x=0, y=0, z=50),
        "bystander-1": _healthy(80.0, x=30, y=0, z=50),    # 30 m
        "bystander-2": _healthy(70.0, x=0, y=80, z=50),    # 80 m
        "far-away": _healthy(60.0, x=500, y=0, z=50),       # 500 m
    }
    comms = {k: 100.0 for k in telemetry}

    events = [
        {"vehicle_id": "shooter", "effector_id": "rf_jam", "timestamp": 95.0},
    ]
    actions = engine.evaluate(
        f, telemetry, comms, now=100.0,
        active_effector_events=events,
    )
    holds = [a for a in actions if a.kind == "hold_position"]
    held = {a.vehicle_id for a in holds}
    assert "bystander-1" in held
    assert "bystander-2" in held
    assert "far-away" not in held
    assert "shooter" not in held


def test_effector_freeze_window_expires(engine):
    f = Fleet(name="Charlie")
    f.add_member("shooter", FleetRole.EFFECTOR.value)
    f.add_member("bystander-1", FleetRole.FOLLOWER.value)

    telemetry = {
        "shooter": _healthy(90.0, x=0, y=0, z=50),
        "bystander-1": _healthy(80.0, x=30, y=0, z=50),
    }
    comms = {k: 100.0 for k in telemetry}

    # Effector fired 60 s ago, window is 30 s
    events = [
        {"vehicle_id": "shooter", "effector_id": "rf_jam", "timestamp": 40.0},
    ]
    actions = engine.evaluate(
        f, telemetry, comms, now=100.0,
        active_effector_events=events,
    )
    assert [a for a in actions if a.kind == "hold_position"] == []


def test_effector_freeze_ignores_events_without_position(engine):
    f = Fleet(name="Charlie")
    f.add_member("shooter", FleetRole.EFFECTOR.value)
    f.add_member("bystander-1", FleetRole.FOLLOWER.value)

    telemetry = {
        "bystander-1": _healthy(80.0, x=30, y=0, z=50),
        # no entry for shooter
    }
    comms = {"bystander-1": 100.0}
    events = [{"vehicle_id": "shooter", "effector_id": "rf_jam", "timestamp": 95.0}]
    actions = engine.evaluate(
        f, telemetry, comms, now=100.0,
        active_effector_events=events,
    )
    assert [a for a in actions if a.kind == "hold_position"] == []


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------

def test_multiple_policies_fire_together(engine, three_vehicle_fleet):
    """Leader lost + effector fired simultaneously."""
    telemetry = {
        "leader-1": _healthy(90.0, x=0, y=0, z=50),
        "follower-1": _healthy(80.0, x=30, y=0, z=50),
        "follower-2": _healthy(70.0, x=0, y=80, z=50),
    }
    comms = {"leader-1": 0.0, "follower-1": 100.0, "follower-2": 100.0}
    events = [
        {"vehicle_id": "leader-1", "effector_id": "rf_jam", "timestamp": 95.0},
    ]
    actions = engine.evaluate(
        three_vehicle_fleet, telemetry, comms, now=100.0,
        active_effector_events=events,
    )
    kinds = [a.kind for a in actions]
    assert "promote_leader" in kinds
    assert "hold_position" in kinds


def test_policy_action_roundtrip():
    a = PolicyAction(kind="promote_leader", vehicle_id="v1",
                     reason="test", parameters={"battery": 80})
    d = a.to_dict()
    assert d["kind"] == "promote_leader"
    assert d["vehicle_id"] == "v1"
    assert d["parameters"]["battery"] == 80

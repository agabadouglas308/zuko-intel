"""Phase 10.2 — comms-loss policy tests."""
import pytest

from src.fleet import Fleet, FleetRole, CommsLossPolicy, SwarmPolicyEngine


def test_policy_defaults_to_noop():
    p = CommsLossPolicy()
    assert p.action == "continue"
    assert p.is_noop()


def test_policy_roundtrip():
    p = CommsLossPolicy(timeout_s=8.0, action="rtl")
    d = p.to_dict()
    p2 = CommsLossPolicy.from_dict(d)
    assert p2.timeout_s == 8.0
    assert p2.action == "rtl"


def test_policy_rejects_invalid_action():
    p = CommsLossPolicy.from_dict({"action": "explode"})
    assert p.action == "continue"


def test_fleet_roundtrip_with_policy():
    f = Fleet(name="With Policy")
    f.add_member("v1", FleetRole.LEADER.value)
    f.comms_loss_policy = CommsLossPolicy(timeout_s=5.0, action="hold")
    d = f.to_dict()
    f2 = Fleet.from_dict(d)
    assert f2.comms_loss_policy is not None
    assert f2.comms_loss_policy.action == "hold"
    assert f2.comms_loss_policy.timeout_s == 5.0


def test_engine_no_actions_without_policy():
    f = Fleet(name="No Policy")
    f.add_member("v1", FleetRole.LEADER.value)
    eng = SwarmPolicyEngine(comms_timeout_s=5.0)
    actions = eng.evaluate(
        fleet=f,
        telemetry={"v1": {"status": "flying", "battery": 80, "position": {"x": 0, "y": 0, "z": 20}}},
        comms_last_seen={"v1": 100.0},
        now=200.0,
    )
    assert not any(a.kind.startswith("comms_loss_") for a in actions)


def test_engine_actions_when_policy_set():
    f = Fleet(name="With Policy")
    f.add_member("v1", FleetRole.LEADER.value)
    f.comms_loss_policy = CommsLossPolicy(timeout_s=5.0, action="rtl")

    eng = SwarmPolicyEngine(comms_timeout_s=1000.0)  # disable leader handoff
    actions = eng.evaluate(
        fleet=f,
        telemetry={"v1": {"status": "flying", "battery": 80, "position": {"x": 0, "y": 0, "z": 20}}},
        comms_last_seen={"v1": 100.0},   # 100s ago
        now=200.0,
    )
    loss_actions = [a for a in actions if a.kind.startswith("comms_loss_")]
    assert len(loss_actions) == 1
    assert loss_actions[0].kind == "comms_loss_rtl"
    assert loss_actions[0].parameters["action"] == "rtl"


def test_engine_skips_vehicle_within_timeout():
    f = Fleet(name="With Policy")
    f.add_member("v1", FleetRole.LEADER.value)
    f.comms_loss_policy = CommsLossPolicy(timeout_s=30.0, action="land")

    eng = SwarmPolicyEngine(comms_timeout_s=1000.0)
    actions = eng.evaluate(
        fleet=f,
        telemetry={"v1": {"status": "flying", "battery": 80, "position": {"x": 0, "y": 0, "z": 20}}},
        comms_last_seen={"v1": 195.0},  # 5s ago
        now=200.0,
    )
    assert not any(a.kind.startswith("comms_loss_") for a in actions)


def test_engine_noop_policy_produces_no_action():
    f = Fleet(name="Continue")
    f.add_member("v1", FleetRole.LEADER.value)
    f.comms_loss_policy = CommsLossPolicy(timeout_s=5.0, action="continue")

    eng = SwarmPolicyEngine(comms_timeout_s=1000.0)
    actions = eng.evaluate(
        fleet=f,
        telemetry={"v1": {"status": "flying", "battery": 80, "position": {"x": 0, "y": 0, "z": 20}}},
        comms_last_seen={"v1": 100.0},
        now=200.0,
    )
    assert not any(a.kind.startswith("comms_loss_") for a in actions)

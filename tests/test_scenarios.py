"""
Phase 8.5 — Scenario library tests.
"""
import pytest

from src.fleet import scenarios
from src.fleet.fleet import FleetRole


def test_list_scenarios():
    names = scenarios.list_scenarios()
    assert "patrol" in names
    assert "search_and_contain" in names
    assert "relay_chain" in names


def test_load_patrol():
    s = scenarios.load("patrol")
    assert s["name"] == "patrol"
    assert isinstance(s["fleet"], type(s["fleet"]))
    assert len(s["fleet"].members) == 4
    assert s["fleet"].get_leader() is not None
    assert s["mission"]["mission_type"] == "perimeter"


def test_load_search_and_contain():
    s = scenarios.load("search_and_contain")
    assert len(s["fleet"].members) == 3
    # Has an effector role
    effectors = s["fleet"].get_effectors()
    assert len(effectors) >= 1


def test_load_relay_chain():
    s = scenarios.load("relay_chain")
    assert len(s["fleet"].members) == 3
    roles = {m.role for m in s["fleet"].members}
    assert FleetRole.LEADER.value in roles


def test_load_unknown_scenario():
    with pytest.raises(KeyError):
        scenarios.load("does_not_exist")


def test_every_scenario_has_required_keys():
    for name in scenarios.list_scenarios():
        s = scenarios.load(name)
        assert "name" in s
        assert "fleet" in s
        assert "mission" in s
        assert "notes" in s
        assert "vehicle_ids" in s["mission"]
        assert "mission_type" in s["mission"]

"""
Layer 2 end-to-end test.

A joint fleet scenario: an aerial survey, a ground perimeter patrol,
a maritime patrol, and a static sensor tower, all sharing one
capability -> translator -> backend -> telemetry pipeline.

This is the Layer 2 capstone. It proves three things at once:

  1. The same pipeline handles all four vehicle classes.
  2. Each class executes its own command vocabulary.
  3. Each backend refuses foreign commands, even if the translator
     is bypassed (defense in depth).
"""
import pytest

from src.capability import preset, command_translator
from src.agent_runtime.backends import (
    MockFixedWingBackend,
    MockRoverBackend,
    MockMaritimeBackend,
    MockTowerBackend,
)


async def _execute(backend, plan):
    """Translate `plan` for this backend's profile, then execute it.

    Returns (accepted_actions, refused_actions, final_telemetry).
    """
    cmds = command_translator.translate_plan(plan, backend.profile)
    accepted, refused = [], []
    for c in cmds:
        ok = await backend.send_command(c.action, c.parameters)
        (accepted if ok else refused).append(c.action)
    t = await backend.read_telemetry()
    return accepted, refused, t


# ---------------------------------------------------------------------------
# The capstone: one fleet, four classes, four command sequences
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fleet_e2e_all_four_classes():
    fw = MockFixedWingBackend("fw-01", preset("fixed_wing_survey"))
    rover = MockRoverBackend("rover-01", preset("rover_perimeter"))
    usv = MockMaritimeBackend("usv-01", preset("maritime_patrol"))
    tower = MockTowerBackend("tower-01", preset("tower_sentry"))

    # ---- Fixed-wing aerial survey ---------------------------------
    fw_plan = [
        {"task_type": "takeoff", "parameters": {"altitude": 100}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 500, "y": 0, "z": 100}, "order_index": 1},
        {"task_type": "hover", "parameters": {"seconds": 30}, "order_index": 2},
        {"task_type": "rtl", "parameters": {}, "order_index": 3},
        {"task_type": "land", "parameters": {}, "order_index": 4},
    ]
    fw_accepted, fw_refused, fw_t = await _execute(fw, fw_plan)
    assert fw_refused == [], f"fixed-wing refused: {fw_refused}"
    assert fw_accepted[0] == "takeoff"
    assert "navigate" in fw_accepted
    assert "loiter" in fw_accepted         # fixed-wings loiter, not hover
    assert "hover" not in fw_accepted
    assert fw_accepted[-1] == "land"
    assert fw_t["status"] == "landed"

    # ---- Ground rover perimeter -----------------------------------
    rover_plan = [
        {"task_type": "navigate", "parameters": {"x": 50, "y": 0, "z": 0}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 50, "y": 50, "z": 0}, "order_index": 1},
        {"task_type": "rtl", "parameters": {}, "order_index": 2},
        {"task_type": "land", "parameters": {}, "order_index": 3},
    ]
    rover_accepted, rover_refused, rover_t = await _execute(rover, rover_plan)
    assert rover_refused == []
    assert rover_accepted.count("navigate") == 2
    assert "rtl" in rover_accepted
    assert "stop" in rover_accepted        # land -> stop for rover
    assert "takeoff" not in rover_accepted
    assert rover_t["status"] == "stopped"

    # ---- Maritime patrol ------------------------------------------
    usv_plan = [
        {"task_type": "navigate", "parameters": {"x": 200, "y": 0, "z": 0}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 200, "y": 200, "z": 0}, "order_index": 1},
        {"task_type": "rtl", "parameters": {}, "order_index": 2},
        {"task_type": "land", "parameters": {}, "order_index": 3},
    ]
    usv_accepted, usv_refused, usv_t = await _execute(usv, usv_plan)
    assert usv_refused == []
    assert usv_accepted.count("navigate") == 2
    assert "stop" in usv_accepted
    assert usv_t["status"] == "holding"    # maritime vocabulary

    # ---- Tower observation ----------------------------------------
    tower_plan = [
        {"task_type": "observe", "parameters": {"duration_s": 120}, "order_index": 0},
    ]
    tower_accepted, tower_refused, tower_t = await _execute(tower, tower_plan)
    assert tower_refused == []
    assert "observe" in tower_accepted
    assert tower_t["status"] == "observing"

    # ---- The agnostic invariants ----------------------------------
    # Four vehicles, one pipeline. Rover and maritime legitimately
    # share command names (navigate/rtl/stop) because the translator
    # maps the same motion primitives; their distinction lives in
    # status vocabulary (stopped vs holding), verified above.
    #
    # What must be true:
    #   1. Fixed-wing is uniquely aerial: it loiters, never hovers.
    #   2. Tower is uniquely non-mobile: it only observes.
    #   3. Rover and maritime share commands but differ in status.
    fw_seq  = tuple(fw_accepted)
    rv_seq  = tuple(rover_accepted)
    usv_seq = tuple(usv_accepted)
    tw_seq  = tuple(tower_accepted)

    # 1. Fixed-wing unique in the air.
    assert "hover" not in fw_seq
    assert "loiter" in fw_seq

    # 2. Tower unique in lacking motion.
    assert tw_seq == ("observe",)
    for seq in (fw_seq, rv_seq, usv_seq):
        assert "navigate" in seq
        assert "observe" not in seq

    # 3. Rover and maritime share command vocabulary ...
    assert rv_seq == usv_seq
    # ... but their status vocabularies diverge (already asserted).
    assert rover_t["status"] == "stopped"
    assert usv_t["status"] == "holding"

    # Cross-class safety: no vehicle accepted foreign vocabulary.
    assert "takeoff" not in rv_seq
    assert "takeoff" not in usv_seq
    assert "hover"   not in fw_seq


# ---------------------------------------------------------------------------
# Safety net: each backend refuses foreign commands
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_safety_net_rejects_foreign_commands():
    cases = [
        (MockFixedWingBackend("fw-sn", preset("fixed_wing_survey")), "hover"),
        (MockRoverBackend("rv-sn", preset("rover_perimeter")), "takeoff"),
        (MockMaritimeBackend("usv-sn", preset("maritime_patrol")), "takeoff"),
        (MockTowerBackend("tw-sn", preset("tower_sentry")), "navigate"),
    ]
    for backend, forbidden in cases:
        ok = await backend.send_command(forbidden, {})
        assert ok is False, f"{backend.vehicle_id} accepted forbidden '{forbidden}'"
        assert len(backend.commands) == 0


# ---------------------------------------------------------------------------
# Telemetry shape is uniform across classes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fleet_telemetry_shape_is_uniform():
    fleet = [
        MockFixedWingBackend("fw-tel", preset("fixed_wing_survey")),
        MockRoverBackend("rv-tel", preset("rover_perimeter")),
        MockMaritimeBackend("usv-tel", preset("maritime_patrol")),
        MockTowerBackend("tw-tel", preset("tower_sentry")),
    ]
    ids = set()
    for b in fleet:
        t = await b.read_telemetry()
        assert set(t.keys()) >= {"status", "battery", "position"}
        assert set(t["position"].keys()) == {"x", "y", "z"}
        ids.add(b.vehicle_id)
    assert len(ids) == 4

"""
Tests for the four mock vehicle backends.

Proves that the same abstract mission translates to different command
sequences per vehicle class, and that each backend enforces its own
capability profile as a safety net.
"""
import pytest

from src.capability import preset, command_translator
from src.agent_runtime.backends import (
    MockFixedWingBackend,
    MockRoverBackend,
    MockMaritimeBackend,
    MockTowerBackend,
)


# ---------------------------------------------------------------------------
# Fixed-wing
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fixed_wing_accepts_translated_plan():
    fw = preset("fixed_wing_survey")
    backend = MockFixedWingBackend("fw-01", fw)

    plan = [
        {"task_type": "takeoff", "parameters": {"altitude": 30}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 200, "y": 100, "z": 30}, "order_index": 1},
        {"task_type": "hover", "parameters": {"seconds": 10}, "order_index": 2},
        {"task_type": "land", "parameters": {}, "order_index": 3},
    ]
    commands = command_translator.translate_plan(plan, fw)

    for cmd in commands:
        ok = await backend.send_command(cmd.action, cmd.parameters)
        assert ok, f"fixed-wing refused {cmd.action}"

    # takeoff + navigate + loiter + loiter + land = 5
    assert len(backend.commands) == 5
    assert backend.commands[0][0] == "takeoff"
    assert backend.commands[1][0] == "navigate"
    assert backend.commands[2][0] == "loiter"
    assert backend.commands[3][0] == "loiter"
    assert backend.commands[4][0] == "land"

    t = await backend.read_telemetry()
    assert t["status"] == "landed"


@pytest.mark.asyncio
async def test_fixed_wing_refuses_hover_directly():
    """Safety net: even if the translator is bypassed, the backend refuses."""
    fw = preset("fixed_wing_survey")
    backend = MockFixedWingBackend("fw-02", fw)
    ok = await backend.send_command("hover", {"seconds": 5})
    assert ok is False
    assert len(backend.commands) == 0


# ---------------------------------------------------------------------------
# Rover
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rover_executes_movement_plan():
    rover = preset("rover_perimeter")
    backend = MockRoverBackend("rover-01", rover)

    plan = [
        {"task_type": "navigate", "parameters": {"x": 50, "y": 30, "z": 0}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 100, "y": 60, "z": 0}, "order_index": 1},
        {"task_type": "rtl", "parameters": {}, "order_index": 2},
        {"task_type": "land", "parameters": {}, "order_index": 3},
    ]
    commands = command_translator.translate_plan(plan, rover)
    for cmd in commands:
        ok = await backend.send_command(cmd.action, cmd.parameters)
        assert ok, f"rover refused {cmd.action}"

    # navigate + navigate + rtl + stop (land -> stop for rover)
    actions = [c[0] for c in backend.commands]
    assert actions == ["navigate", "navigate", "rtl", "stop"]

    t = await backend.read_telemetry()
    assert t["status"] == "stopped"


@pytest.mark.asyncio
async def test_rover_refuses_takeoff():
    rover = preset("rover_perimeter")
    backend = MockRoverBackend("rover-02", rover)
    ok = await backend.send_command("takeoff", {"altitude": 20})
    assert ok is False


@pytest.mark.asyncio
async def test_rover_refuses_hover():
    rover = preset("rover_perimeter")
    backend = MockRoverBackend("rover-03", rover)
    ok = await backend.send_command("hover", {"seconds": 5})
    assert ok is False


# ---------------------------------------------------------------------------
# Maritime
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_maritime_executes_patrol():
    usv = preset("maritime_patrol")
    backend = MockMaritimeBackend("usv-01", usv)

    plan = [
        {"task_type": "navigate", "parameters": {"x": 100, "y": 0, "z": 0}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 100, "y": 100, "z": 0}, "order_index": 1},
        {"task_type": "rtl", "parameters": {}, "order_index": 2},
        {"task_type": "land", "parameters": {}, "order_index": 3},
    ]
    commands = command_translator.translate_plan(plan, usv)
    for cmd in commands:
        ok = await backend.send_command(cmd.action, cmd.parameters)
        assert ok

    # navigate + navigate + rtl + stop
    actions = [c[0] for c in backend.commands]
    assert actions == ["navigate", "navigate", "rtl", "stop"]

    t = await backend.read_telemetry()
    assert t["status"] == "holding"


# ---------------------------------------------------------------------------
# Tower
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tower_only_observes_and_warns():
    tower = preset("tower_sentry")
    backend = MockTowerBackend("tower-01", tower)

    ok1 = await backend.send_command("observe", {"duration_s": 30})
    assert ok1 is True

    ok2 = await backend.send_command("warn", {"intensity": "high"})
    assert ok2 is True

    t = await backend.read_telemetry()
    assert t["status"] == "warning"

    assert len(backend.commands) == 2


@pytest.mark.asyncio
async def test_tower_refuses_navigate():
    tower = preset("tower_sentry")
    backend = MockTowerBackend("tower-02", tower)
    ok = await backend.send_command("navigate", {"x": 10, "y": 10, "z": 10})
    assert ok is False


@pytest.mark.asyncio
async def test_tower_refuses_takeoff():
    tower = preset("tower_sentry")
    backend = MockTowerBackend("tower-03", tower)
    ok = await backend.send_command("takeoff", {"altitude": 20})
    assert ok is False


# ---------------------------------------------------------------------------
# Same abstract plan, four different command sequences
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_same_plan_different_classes():
    """
    The same abstract waypoint mission translates differently per class.
    This is the proof that ZukoIntel's agnosticism is real.
    """
    plan = [
        {"task_type": "takeoff", "parameters": {"altitude": 30}, "order_index": 0},
        {"task_type": "navigate", "parameters": {"x": 100, "y": 100, "z": 30}, "order_index": 1},
        {"task_type": "hover", "parameters": {"seconds": 5}, "order_index": 2},
        {"task_type": "land", "parameters": {}, "order_index": 3},
    ]

    # Quadcopter
    quad = preset("quadcopter_small")
    quad_cmds = [c.action for c in command_translator.translate_plan(plan, quad)]

    # Fixed-wing (hover -> loiter)
    fw = preset("fixed_wing_survey")
    fw_cmds = [c.action for c in command_translator.translate_plan(plan, fw)]

    # These two command sequences must be different.
    assert quad_cmds != fw_cmds
    assert "hover" in quad_cmds
    assert "hover" not in fw_cmds
    assert fw_cmds.count("loiter") >= 1

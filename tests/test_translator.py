"""
Tests for the CommandTranslator. Layer 2 translation rules.
"""
import pytest

from src.capability import (
    CommandTranslator,
    TranslatedCommand,
    TranslationError,
    preset,
)


@pytest.fixture
def translator():
    return CommandTranslator()


@pytest.fixture
def quadcopter():
    return preset("quadcopter_small")


@pytest.fixture
def fixed_wing():
    return preset("fixed_wing_survey")


@pytest.fixture
def rover():
    return preset("rover_perimeter")


@pytest.fixture
def tower():
    return preset("tower_sentry")


# ---------------------------------------------------------------------------
# Takeoff
# ---------------------------------------------------------------------------

def test_quadcopter_takeoff(translator, quadcopter):
    cmds = translator.translate({"task_type": "takeoff", "parameters": {"altitude": 25}}, quadcopter)
    assert len(cmds) == 1
    assert cmds[0].action == "takeoff"
    assert cmds[0].parameters["altitude"] == 25.0


def test_fixed_wing_takeoff(translator, fixed_wing):
    cmds = translator.translate({"task_type": "takeoff", "parameters": {"altitude": 30}}, fixed_wing)
    assert cmds[0].action == "takeoff"


def test_rover_cannot_takeoff(translator, rover):
    with pytest.raises(TranslationError):
        translator.translate({"task_type": "takeoff", "parameters": {}}, rover)


def test_tower_cannot_takeoff(translator, tower):
    with pytest.raises(TranslationError):
        translator.translate({"task_type": "takeoff", "parameters": {}}, tower)


# ---------------------------------------------------------------------------
# Navigate
# ---------------------------------------------------------------------------

def test_quadcopter_navigate_direct(translator, quadcopter):
    cmds = translator.translate(
        {"task_type": "navigate", "parameters": {"x": 100, "y": 50, "z": 20}},
        quadcopter,
    )
    assert len(cmds) == 1
    assert cmds[0].action == "navigate"
    assert cmds[0].parameters == {"x": 100.0, "y": 50.0, "z": 20.0}


def test_rover_navigate_strips_altitude(translator, rover):
    cmds = translator.translate(
        {"task_type": "navigate", "parameters": {"x": 100, "y": 50, "z": 20}},
        rover,
    )
    assert len(cmds) == 1
    assert cmds[0].action == "navigate"
    # Altitude is gone
    assert "z" not in cmds[0].parameters
    assert cmds[0].parameters == {"x": 100.0, "y": 50.0}


def test_fixed_wing_navigate_expands_to_two_commands(translator, fixed_wing):
    cmds = translator.translate(
        {"task_type": "navigate", "parameters": {"x": 100, "y": 50, "z": 20}},
        fixed_wing,
    )
    assert len(cmds) == 2
    assert cmds[0].action == "navigate"
    assert cmds[1].action == "loiter"
    assert cmds[1].parameters["x"] == 100.0
    assert cmds[1].parameters["y"] == 50.0


def test_tower_cannot_navigate(translator, tower):
    with pytest.raises(TranslationError):
        translator.translate(
            {"task_type": "navigate", "parameters": {"x": 100, "y": 50, "z": 20}},
            tower,
        )


# ---------------------------------------------------------------------------
# Hover
# ---------------------------------------------------------------------------

def test_quadcopter_hover(translator, quadcopter):
    cmds = translator.translate({"task_type": "hover", "parameters": {"seconds": 12}}, quadcopter)
    assert len(cmds) == 1
    assert cmds[0].action == "hover"
    assert cmds[0].parameters["seconds"] == 12


def test_fixed_wing_hover_converted_to_loiter(translator, fixed_wing):
    cmds = translator.translate({"task_type": "hover", "parameters": {"seconds": 12}}, fixed_wing)
    assert len(cmds) == 1
    assert cmds[0].action == "loiter"


def test_rover_cannot_hover(translator, rover):
    with pytest.raises(TranslationError):
        translator.translate({"task_type": "hover", "parameters": {"seconds": 5}}, rover)


# ---------------------------------------------------------------------------
# Land
# ---------------------------------------------------------------------------

def test_quadcopter_land(translator, quadcopter):
    cmds = translator.translate({"task_type": "land", "parameters": {}}, quadcopter)
    assert cmds[0].action == "land"


def test_rover_land_becomes_stop(translator, rover):
    cmds = translator.translate({"task_type": "land", "parameters": {}}, rover)
    assert cmds[0].action == "stop"


# ---------------------------------------------------------------------------
# Warn and contain
# ---------------------------------------------------------------------------

def test_quadcopter_can_warn(translator, quadcopter):
    cmds = translator.translate({"task_type": "warn", "parameters": {}}, quadcopter)
    assert cmds[0].action == "warn"


def test_tower_can_warn(translator, tower):
    cmds = translator.translate({"task_type": "warn", "parameters": {}}, tower)
    assert cmds[0].action == "warn"


def test_fixed_wing_cannot_contain(translator, fixed_wing):
    with pytest.raises(TranslationError):
        translator.translate({"task_type": "contain", "parameters": {}}, fixed_wing)


def test_rover_can_contain(translator, rover):
    cmds = translator.translate({"task_type": "contain", "parameters": {}}, rover)
    assert cmds[0].action == "contain"


# ---------------------------------------------------------------------------
# Plan-level translation
# ---------------------------------------------------------------------------

def test_full_plan_quadcopter(translator, quadcopter):
    plan = [
        {"task_type": "takeoff", "parameters": {"altitude": 20}},
        {"task_type": "navigate", "parameters": {"x": 50, "y": 50, "z": 20}},
        {"task_type": "hover", "parameters": {"seconds": 5}},
        {"task_type": "land", "parameters": {}},
    ]
    cmds = translator.translate_plan(plan, quadcopter)
    assert len(cmds) == 4
    assert [c.action for c in cmds] == ["takeoff", "navigate", "hover", "land"]


def test_full_plan_fixed_wing_expands(translator, fixed_wing):
    plan = [
        {"task_type": "takeoff", "parameters": {"altitude": 30}},
        {"task_type": "navigate", "parameters": {"x": 200, "y": 100, "z": 30}},
        {"task_type": "hover", "parameters": {"seconds": 10}},
        {"task_type": "land", "parameters": {}},
    ]
    cmds = translator.translate_plan(plan, fixed_wing)
    # takeoff + (navigate + loiter) + loiter + land = 5
    assert len(cmds) == 5
    assert [c.action for c in cmds] == ["takeoff", "navigate", "loiter", "loiter", "land"]


def test_plan_with_infeasible_task_reports_index(translator, tower):
    plan = [
        {"task_type": "observe", "parameters": {}},
        {"task_type": "navigate", "parameters": {"x": 100, "y": 100, "z": 20}},
    ]
    with pytest.raises(TranslationError) as exc:
        translator.translate_plan(plan, tower)
    assert "Task 1" in str(exc.value)
    assert "navigate" in str(exc.value)

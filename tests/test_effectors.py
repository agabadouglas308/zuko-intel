"""
Phase 7 — Effector tests.

Covers:
  - EffectorProfile parsing / query helpers
  - Presets declare effectors for every vehicle class
  - Translator: follow, warn_acoustic, warn_visual, effector dispatches,
    non_kinetic_intercept umbrella, kinetic gate
  - PCS: authorization tier, prohibition checks, missing effector
  - Audit: append_effector_node
  - Simulator: accepts effector commands
"""
import time
import uuid

import pytest

from src.capability.profile import (
    CapabilityProfile,
    CommandPrimitive,
    EffectorProfile,
    MobilityType,
)
from src.capability.presets import preset, list_presets
from src.capability.translator import command_translator, TranslationError
from src.mce.pcs.mission_pcs import MissionPCS
from src.simulation.vehicle import VehicleSimulator
from backend.services.decision_audit_service import (
    DecisionAuditService,
    NODE_EFFECTOR,
)


# ---------------------------------------------------------------------------
# EffectorProfile
# ---------------------------------------------------------------------------

def test_effector_profile_from_dict_roundtrip():
    e = EffectorProfile(
        id="rf_jammer",
        category="electronic",
        lethality="reversible",
        min_authorization_tier=4,
        range_m=500.0,
        prohibitions=["civilian_airspace"],
    )
    d = e.to_dict()
    e2 = EffectorProfile.from_dict(d)
    assert e2.id == e.id
    assert e2.category == e.category
    assert e2.min_authorization_tier == 4
    assert e2.prohibitions == ["civilian_airspace"]


def test_capability_profile_has_effector():
    p = CapabilityProfile.from_dict({
        "mobility": "quadcopter",
        "effectors": [
            {"id": "rf_jam", "category": "electronic",
             "lethality": "reversible", "min_authorization_tier": 4},
        ],
    })
    assert p.has_effector("rf_jam") is True
    assert p.has_effector("net_capture") is False


def test_capability_profile_get_effector():
    p = CapabilityProfile.from_dict({
        "mobility": "quadcopter",
        "effectors": [
            {"id": "rf_jam", "category": "electronic",
             "lethality": "reversible", "min_authorization_tier": 4,
             "range_m": 500.0},
        ],
    })
    e = p.get_effector("rf_jam")
    assert e is not None
    assert e.range_m == 500.0
    assert p.get_effector("missing") is None


def test_capability_profile_effectors_by_category():
    p = CapabilityProfile.from_dict({
        "mobility": "quadcopter",
        "effectors": [
            {"id": "rf_jam", "category": "electronic",
             "lethality": "reversible", "min_authorization_tier": 4},
            {"id": "laser_dazzle", "category": "directed_energy",
             "lethality": "non_lethal", "min_authorization_tier": 5},
            {"id": "warn_visual", "category": "physical",
             "lethality": "non_lethal", "min_authorization_tier": 3},
        ],
    })
    assert len(p.effectors_by_category("electronic")) == 1
    assert len(p.effectors_by_category("directed_energy")) == 1
    assert len(p.effectors_by_category("physical")) == 1
    assert len(p.effectors_by_category("kinetic")) == 0


def test_effectors_survive_to_dict():
    p = CapabilityProfile.from_dict({
        "mobility": "quadcopter",
        "effectors": [
            {"id": "rf_jam", "category": "electronic",
             "lethality": "reversible", "min_authorization_tier": 4},
        ],
    })
    d = p.to_dict()
    assert "effectors" in d
    assert d["effectors"][0]["id"] == "rf_jam"


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", list_presets())
def test_every_preset_loads_and_has_effectors_field(name):
    p = preset(name)
    assert hasattr(p, "effectors")
    assert isinstance(p.effectors, list)


def test_quadcopter_has_expected_effectors():
    p = preset("quadcopter_small")
    ids = {e.id for e in p.effectors}
    assert "warn_acoustic" in ids
    assert "warn_visual" in ids
    assert "rf_jam" in ids
    assert "net_capture" in ids


def test_tower_has_wide_effector_suite():
    p = preset("tower_sentry")
    ids = {e.id for e in p.effectors}
    assert "rf_jam" in ids
    assert "gnss_spoof" in ids
    assert "laser_dazzle" in ids
    assert "hpm" in ids


def test_fixed_wing_has_laser_but_no_net():
    p = preset("fixed_wing_survey")
    ids = {e.id for e in p.effectors}
    assert "laser_dazzle" in ids
    assert "net_capture" not in ids


# ---------------------------------------------------------------------------
# Translator — follow
# ---------------------------------------------------------------------------

def test_follow_quadcopter():
    cmds = command_translator.translate(
        {"task_type": "follow", "parameters": {"x": 50, "y": 50, "z": 20}},
        preset("quadcopter_small"),
    )
    assert cmds[0].action == "navigate"
    assert cmds[0].parameters["x"] == 50.0


def test_follow_fixed_wing_loiters():
    cmds = command_translator.translate(
        {"task_type": "follow", "parameters": {"x": 10, "y": 10, "z": 30}},
        preset("fixed_wing_survey"),
    )
    actions = [c.action for c in cmds]
    assert actions == ["navigate", "loiter"]


def test_follow_rover_strips_altitude():
    cmds = command_translator.translate(
        {"task_type": "follow", "parameters": {"x": 10, "y": 10, "z": 5}},
        preset("rover_perimeter"),
    )
    assert cmds[0].action == "navigate"
    assert "z" not in cmds[0].parameters


def test_follow_tower_rejected():
    with pytest.raises(TranslationError):
        command_translator.translate(
            {"task_type": "follow", "parameters": {"x": 1, "y": 1, "z": 1}},
            preset("tower_sentry"),
        )


# ---------------------------------------------------------------------------
# Translator — warn_acoustic / warn_visual
# ---------------------------------------------------------------------------

def test_warn_acoustic_quad():
    cmds = command_translator.translate(
        {"task_type": "warn_acoustic", "parameters": {}},
        preset("quadcopter_small"),
    )
    assert cmds[0].action == "warn_acoustic"


def test_warn_visual_quad():
    cmds = command_translator.translate(
        {"task_type": "warn_visual", "parameters": {}},
        preset("quadcopter_small"),
    )
    assert cmds[0].action == "warn_visual"


# ---------------------------------------------------------------------------
# Translator — effectors
# ---------------------------------------------------------------------------

def test_rf_jam_quad():
    cmds = command_translator.translate(
        {"task_type": "rf_jam", "parameters": {"standoff_m": 100}},
        preset("quadcopter_small"),
    )
    assert cmds[0].action == "rf_jam"
    assert cmds[0].parameters["standoff_m"] == 100.0


def test_rf_jam_fixed_wing():
    cmds = command_translator.translate(
        {"task_type": "rf_jam", "parameters": {}},
        preset("fixed_wing_survey"),
    )
    assert cmds[0].action == "rf_jam"


def test_net_capture_quad():
    cmds = command_translator.translate(
        {"task_type": "net_capture", "parameters": {}},
        preset("quadcopter_small"),
    )
    assert cmds[0].action == "net_capture"


def test_net_capture_fixed_wing_rejected():
    with pytest.raises(TranslationError):
        command_translator.translate(
            {"task_type": "net_capture", "parameters": {}},
            preset("fixed_wing_survey"),
        )


def test_laser_dazzle_tower():
    cmds = command_translator.translate(
        {"task_type": "laser_dazzle", "parameters": {}},
        preset("tower_sentry"),
    )
    assert cmds[0].action == "laser_dazzle"


def test_hpm_tower():
    cmds = command_translator.translate(
        {"task_type": "hpm", "parameters": {}},
        preset("tower_sentry"),
    )
    assert cmds[0].action == "hpm"


# ---------------------------------------------------------------------------
# Translator — non_kinetic_intercept umbrella
# ---------------------------------------------------------------------------

def test_nki_umbrella_resolves_to_rf_jam():
    cmds = command_translator.translate(
        {"task_type": "non_kinetic_intercept",
         "parameters": {"effect": "rf_jam", "standoff_m": 50}},
        preset("quadcopter_small"),
    )
    assert cmds[0].action == "rf_jam"


def test_nki_umbrella_requires_effect():
    with pytest.raises(TranslationError):
        command_translator.translate(
            {"task_type": "non_kinetic_intercept", "parameters": {}},
            preset("quadcopter_small"),
        )


def test_nki_umbrella_rejects_missing_effector():
    with pytest.raises(TranslationError):
        command_translator.translate(
            {"task_type": "non_kinetic_intercept",
             "parameters": {"effect": "hpm"}},
            preset("quadcopter_small"),   # quad has no HPM
        )


# ---------------------------------------------------------------------------
# Translator — kinetic gate
# ---------------------------------------------------------------------------

def test_kinetic_requires_authorized_by():
    with pytest.raises(TranslationError):
        command_translator.translate(
            {"task_type": "kinetic_intercept",
             "parameters": {"target": {"x": 1, "y": 1}}},
            preset("quadcopter_small"),
        )


def test_kinetic_rejected_without_profile_declaration():
    with pytest.raises(TranslationError):
        command_translator.translate(
            {"task_type": "kinetic_intercept",
             "parameters": {"target": {"x": 1, "y": 1},
                            "authorized_by": "cmdr-smith"}},
            preset("quadcopter_small"),
        )


def test_kinetic_accepts_when_declared_and_authorized():
    p = CapabilityProfile.from_dict({
        "mobility": "quadcopter",
        "effectors": [
            {"id": "kinetic_intercept", "category": "kinetic",
             "lethality": "lethal_to_equipment",
             "min_authorization_tier": 6,
             "prohibitions": ["personnel"]},
        ],
    })
    cmds = command_translator.translate(
        {"task_type": "kinetic_intercept",
         "parameters": {"target": {"x": 1, "y": 1},
                        "authorized_by": "cmdr-smith"}},
        p,
    )
    assert cmds[0].action == "kinetic_intercept"
    assert cmds[0].parameters["authorized_by"] == "cmdr-smith"


# ---------------------------------------------------------------------------
# PCS — effector validation
# ---------------------------------------------------------------------------

def _telemetry():
    return {"battery": 95.0, "home": [0, 0, 0],
            "position": {"x": 0, "y": 0, "z": 0},
            "gps_ok": True, "motor_ok": True}


def _constraints(tier=5, target_class="drone", civilian=False):
    return {
        "max_altitude": 120,
        "geofence": {"min_x": -500, "max_x": 500,
                     "min_y": -500, "max_y": 500},
        "min_battery_reserve_pct": 20,
        "battery_capacity_wh": 100,
        "authorization_tier": tier,
        "target_class": target_class,
        "target_in_civilian_airspace": civilian,
        "mission_type": "response",
    }


@pytest.fixture
def pcs():
    return MissionPCS()


def test_pcs_accepts_rf_jam_at_tier_4(pcs):
    plan = [{"task_type": "rf_jam", "parameters": {}, "order_index": 0}]
    r = pcs.validate_plan(plan, _constraints(tier=4), _telemetry(),
                          capability_profile=preset("quadcopter_small"))
    assert r["valid"] is True, r["violations"]


def test_pcs_rejects_rf_jam_at_tier_2(pcs):
    plan = [{"task_type": "rf_jam", "parameters": {}, "order_index": 0}]
    r = pcs.validate_plan(plan, _constraints(tier=2), _telemetry(),
                          capability_profile=preset("quadcopter_small"))
    assert r["valid"] is False
    assert any("authorization tier" in v.lower() for v in r["violations"])


def test_pcs_rejects_missing_effector(pcs):
    # Quad does not carry HPM
    plan = [{"task_type": "hpm", "parameters": {}, "order_index": 0}]
    r = pcs.validate_plan(plan, _constraints(tier=7), _telemetry(),
                          capability_profile=preset("quadcopter_small"))
    assert r["valid"] is False
    assert any("hpm" in v.lower() for v in r["violations"])


def test_pcs_enforces_personnel_prohibition(pcs):
    plan = [{"task_type": "net_capture", "parameters": {}, "order_index": 0}]
    r = pcs.validate_plan(
        plan,
        _constraints(tier=5, target_class="person"),
        _telemetry(),
        capability_profile=preset("quadcopter_small"),
    )
    assert r["valid"] is False
    assert any("personnel" in v.lower() for v in r["violations"])


def test_pcs_enforces_civilian_airspace_prohibition(pcs):
    plan = [{"task_type": "rf_jam", "parameters": {}, "order_index": 0}]
    r = pcs.validate_plan(
        plan,
        _constraints(tier=5, civilian=True),
        _telemetry(),
        capability_profile=preset("quadcopter_small"),
    )
    assert r["valid"] is False
    assert any("civilian" in v.lower() for v in r["violations"])


def test_pcs_umbrella_nki_checks_effect_tier(pcs):
    # gnss_spoof requires tier 5, but we run at tier 4
    plan = [{"task_type": "non_kinetic_intercept",
             "parameters": {"effect": "gnss_spoof"}, "order_index": 0}]
    r = pcs.validate_plan(plan, _constraints(tier=4), _telemetry(),
                          capability_profile=preset("quadcopter_small"))
    assert r["valid"] is False
    assert any("authorization tier" in v.lower() for v in r["violations"])


def test_pcs_kinetic_requires_authorized_by(pcs):
    p = CapabilityProfile.from_dict({
        "mobility": "quadcopter",
        "effectors": [
            {"id": "kinetic_intercept", "category": "kinetic",
             "lethality": "lethal_to_equipment",
             "min_authorization_tier": 6},
        ],
    })
    plan = [{"task_type": "kinetic_intercept",
             "parameters": {"target": {"x": 1, "y": 1}}, "order_index": 0}]
    r = pcs.validate_plan(plan, _constraints(tier=6), _telemetry(),
                          capability_profile=p)
    assert r["valid"] is False
    assert any("authorized_by" in v.lower() for v in r["violations"])


def test_pcs_no_effector_tasks_no_new_violations(pcs):
    """A plan with only navigate tasks is unchanged by Phase 7."""
    plan = [{"task_type": "navigate",
             "parameters": {"x": 10, "y": 10, "z": 20},
             "order_index": 0}]
    r = pcs.validate_plan(plan, _constraints(tier=0), _telemetry(),
                          capability_profile=preset("quadcopter_small"))
    assert r["valid"] is True


# ---------------------------------------------------------------------------
# Simulator — effector acceptance
# ---------------------------------------------------------------------------

def test_simulator_accepts_rf_jam():
    v = VehicleSimulator("sim-effector")
    r = v.command("rf_jam", {"standoff_m": 100, "duration_s": 15})
    assert r["ok"] is True
    assert r["effector"] == "rf_jam"
    assert v.last_effector is not None
    assert v.last_effector["id"] == "rf_jam"


def test_simulator_accepts_net_capture():
    v = VehicleSimulator("sim-effector")
    r = v.command("net_capture", {})
    assert r["ok"] is True
    assert v.last_effector["id"] == "net_capture"


def test_simulator_accepts_warn_acoustic():
    v = VehicleSimulator("sim-effector")
    r = v.command("warn_acoustic", {"intensity": "high"})
    assert r["ok"] is True


def test_simulator_rejects_unknown_command():
    v = VehicleSimulator("sim-effector")
    r = v.command("not_a_real_command", {})
    assert r["ok"] is False


# ---------------------------------------------------------------------------
# Audit — append_effector_node
# ---------------------------------------------------------------------------

def test_audit_service_has_effector_node_type():
    assert NODE_EFFECTOR == "effector"
    from backend.services.decision_audit_service import VALID_NODE_TYPES
    assert NODE_EFFECTOR in VALID_NODE_TYPES


def test_audit_append_effector_node_signature():
    svc = DecisionAuditService()
    assert hasattr(svc, "append_effector_node")
    import inspect
    sig = inspect.signature(svc.append_effector_node)
    params = list(sig.parameters)
    assert "effector_id" in params
    assert "authorized_by" in params
    assert "authorization_tier" in params

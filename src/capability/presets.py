"""
Predefined capability profiles for common vehicle archetypes.

Used in tests and in the fleet simulator to demonstrate that the
mission engine treats different vehicle classes correctly without
any code changes above Layer 2.
"""

from src.capability.profile import CapabilityProfile


QUADCOPTER_SMALL = {
    "mobility": "quadcopter",
    "has_altitude_control": True,
    "has_heading_control": True,
    "can_hover": True,
    "max_horizontal_mps": 15.0,
    "max_climb_mps": 4.0,
    "max_turn_rate_dps": 120.0,
    "battery_capacity_wh": 100.0,
    "max_flight_time_s": 1500.0,
    "sensors": ["camera", "gps", "imu"],
    "actuators": ["light", "speaker"],
    "health_signals": ["gps", "imu", "motor", "battery"],
    "effectors": [
        {"id": "warn_acoustic", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 200.0, "prohibitions": []},
        {"id": "warn_visual", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 300.0, "prohibitions": []},
        {"id": "rf_jam", "category": "electronic", "lethality": "reversible",
         "min_authorization_tier": 4, "range_m": 500.0,
         "prohibitions": ["civilian_airspace"]},
        {"id": "gnss_spoof", "category": "electronic", "lethality": "reversible",
         "min_authorization_tier": 5, "range_m": 400.0,
         "prohibitions": ["civilian_airspace"]},
        {"id": "net_capture", "category": "physical", "lethality": "reversible",
         "min_authorization_tier": 4, "range_m": 15.0,
         "prohibitions": ["personnel"]},
    ],
}

FIXED_WING_SURVEY = {
    "mobility": "fixed_wing",
    "has_altitude_control": True,
    "has_heading_control": True,
    "can_hover": False,
    "max_horizontal_mps": 25.0,
    "max_climb_mps": 3.0,
    "max_turn_rate_dps": 30.0,
    "battery_capacity_wh": 200.0,
    "max_flight_time_s": 3600.0,
    "sensors": ["camera", "gps", "imu"],
    "actuators": [],
    "health_signals": ["gps", "imu", "motor", "battery"],
    "effectors": [
        {"id": "rf_jam", "category": "electronic", "lethality": "reversible",
         "min_authorization_tier": 4, "range_m": 800.0,
         "prohibitions": ["civilian_airspace"]},
        {"id": "laser_dazzle", "category": "directed_energy", "lethality": "non_lethal",
         "min_authorization_tier": 5, "range_m": 300.0,
         "prohibitions": ["personnel"]},
    ],
}

ROVER_PERIMETER = {
    "mobility": "rover",
    "has_altitude_control": False,
    "has_heading_control": True,
    "can_hover": False,
    "max_horizontal_mps": 3.0,
    "max_climb_mps": 0.0,
    "max_turn_rate_dps": 90.0,
    "battery_capacity_wh": 500.0,
    "max_flight_time_s": 28800.0,
    "sensors": ["camera", "gps", "imu"],
    "actuators": ["light", "speaker"],
    "health_signals": ["gps", "imu", "motor", "battery"],
    "effectors": [
        {"id": "warn_acoustic", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 100.0, "prohibitions": []},
        {"id": "warn_visual", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 200.0, "prohibitions": []},
        {"id": "net_capture", "category": "physical", "lethality": "reversible",
         "min_authorization_tier": 4, "range_m": 10.0, "prohibitions": ["personnel"]},
    ],
}

MARITIME_PATROL = {
    "mobility": "maritime",
    "has_altitude_control": False,
    "has_heading_control": True,
    "can_hover": False,
    "max_horizontal_mps": 8.0,
    "max_climb_mps": 0.0,
    "max_turn_rate_dps": 45.0,
    "battery_capacity_wh": 800.0,
    "max_flight_time_s": 14400.0,
    "sensors": ["camera", "radar", "gps"],
    "actuators": ["light", "speaker"],
    "health_signals": ["gps", "imu", "motor", "battery"],
    "effectors": [
        {"id": "warn_acoustic", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 500.0, "prohibitions": []},
        {"id": "warn_visual", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 1000.0, "prohibitions": []},
    ],
}

TOWER_SENTRY = {
    "mobility": "tower",
    "has_altitude_control": False,
    "has_heading_control": True,
    "can_hover": False,
    "max_horizontal_mps": 0.0,
    "max_climb_mps": 0.0,
    "max_turn_rate_dps": 180.0,
    "battery_capacity_wh": 0.0,
    "max_flight_time_s": 0.0,
    "sensors": ["camera", "thermal"],
    "actuators": ["light", "speaker"],
    "health_signals": ["power", "network"],
    "effectors": [
        {"id": "warn_acoustic", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 1000.0, "prohibitions": []},
        {"id": "warn_visual", "category": "physical", "lethality": "non_lethal",
         "min_authorization_tier": 3, "range_m": 2000.0, "prohibitions": []},
        {"id": "rf_jam", "category": "electronic", "lethality": "reversible",
         "min_authorization_tier": 4, "range_m": 2000.0,
         "prohibitions": ["civilian_airspace"]},
        {"id": "gnss_spoof", "category": "electronic", "lethality": "reversible",
         "min_authorization_tier": 5, "range_m": 3000.0,
         "prohibitions": ["civilian_airspace"]},
        {"id": "laser_dazzle", "category": "directed_energy", "lethality": "non_lethal",
         "min_authorization_tier": 5, "range_m": 1500.0,
         "prohibitions": ["personnel"]},
        {"id": "hpm", "category": "directed_energy", "lethality": "reversible",
         "min_authorization_tier": 5, "range_m": 800.0,
         "prohibitions": ["civilian_airspace"]},
    ],
}


def preset(name: str) -> CapabilityProfile:
    """Return a CapabilityProfile for a named preset."""
    presets = {
        "quadcopter_small": QUADCOPTER_SMALL,
        "fixed_wing_survey": FIXED_WING_SURVEY,
        "rover_perimeter": ROVER_PERIMETER,
        "maritime_patrol": MARITIME_PATROL,
        "tower_sentry": TOWER_SENTRY,
    }
    if name not in presets:
        raise KeyError(f"Unknown preset '{name}'. Available: {sorted(presets)}")
    return CapabilityProfile.from_dict(presets[name])


def list_presets():
    return ["quadcopter_small", "fixed_wing_survey", "rover_perimeter",
            "maritime_patrol", "tower_sentry"]

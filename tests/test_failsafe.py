import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pytest
from backend.services.failsafe_service import FailSafeService


@pytest.fixture
def fs():
    return FailSafeService()


def nominal_telemetry():
    return {
        "position": {"x": 0.0, "y": 0.0, "z": 10.0},
        "battery": 90.0,
        "status": "flying",
        "gps_ok": True,
        "motor_ok": True,
    }


def default_constraints():
    return {
        "geofence": {"min_x": -500, "max_x": 500, "min_y": -500, "max_y": 500},
        "battery_critical_pct": 15.0,
        "battery_warning_pct": 25.0,
        "max_altitude_hard_m": 150.0,
        "geofence_margin_m": 5.0,
    }


def test_nominal_returns_none(fs):
    d = fs.evaluate(nominal_telemetry(), default_constraints())
    assert d["action"] == "none"
    assert d["severity"] == "info"


def test_low_battery_triggers_rtl(fs):
    t = nominal_telemetry()
    t["battery"] = 10.0
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "rtl"
    assert d["severity"] == "critical"
    assert d["triggered_by"] == "battery"


def test_battery_warning_does_not_trigger(fs):
    t = nominal_telemetry()
    t["battery"] = 22.0
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "none"
    assert d["severity"] == "warning"


def test_geofence_breach_triggers_land(fs):
    t = nominal_telemetry()
    t["position"] = {"x": 600.0, "y": 0.0, "z": 10.0}
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "land"
    assert d["severity"] == "critical"
    assert d["triggered_by"] == "geofence"


def test_geofence_margin_allows_small_overshoot(fs):
    t = nominal_telemetry()
    # 3 m outside — within the 5 m margin
    t["position"] = {"x": 503.0, "y": 0.0, "z": 10.0}
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "none"


def test_altitude_hard_ceiling_triggers_land(fs):
    t = nominal_telemetry()
    t["position"] = {"x": 0.0, "y": 0.0, "z": 200.0}
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "land"
    assert d["triggered_by"] == "altitude_hard"


def test_motor_failure_triggers_abort(fs):
    t = nominal_telemetry()
    t["motor_ok"] = False
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "abort"
    assert d["severity"] == "critical"
    assert d["triggered_by"] == "motor_ok"


def test_vehicle_failed_status_triggers_abort(fs):
    t = nominal_telemetry()
    t["status"] = "failed"
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "abort"


def test_battery_critical_takes_priority_over_warning(fs):
    t = nominal_telemetry()
    t["battery"] = 5.0
    d = fs.evaluate(t, default_constraints())
    assert d["action"] == "rtl"
    assert d["severity"] == "critical"


def test_motor_failure_takes_priority_over_battery(fs):
    t = nominal_telemetry()
    t["motor_ok"] = False
    t["battery"] = 5.0
    d = fs.evaluate(t, default_constraints())
    # Motor failure is evaluated first — abort has higher priority
    assert d["action"] == "abort"


def test_no_geofence_means_no_geofence_check(fs):
    t = nominal_telemetry()
    t["position"] = {"x": 9999.0, "y": 0.0, "z": 10.0}
    c = default_constraints()
    del c["geofence"]
    d = fs.evaluate(t, c)
    assert d["action"] == "none"

"""Phase 10.1 — visual odometry fusion."""
import math

import numpy as np

from src.simulation.ekf import ExtendedKalmanFilter, EKFConfig
from src.simulation.sensors import SensorSuite
from src.simulation.vehicle import VehicleSimulator


def test_ekf_config_has_vo_fields():
    c = EKFConfig()
    assert c.r_vo == 0.3
    assert c.r_vo_vertical == 0.5


def test_vo_update_pulls_velocity_estimate():
    f = ExtendedKalmanFilter(initial_velocity=(0.0, 0.0, 0.0))
    f.update_visual_odometry(v_east=5.0, v_north=3.0)
    ve, vn, _ = f.velocity
    assert ve > 1.0
    assert vn > 0.5


def test_vo_reduces_velocity_uncertainty():
    f = ExtendedKalmanFilter()
    p_before = float(f.P[3, 3])
    f.update_visual_odometry(v_east=1.0, v_north=1.0)
    assert float(f.P[3, 3]) < p_before


def test_vo_with_vertical():
    f = ExtendedKalmanFilter(initial_velocity=(0.0, 0.0, 0.0))
    f.update_visual_odometry(v_east=2.0, v_north=2.0, v_up=1.5)
    _, _, vu = f.velocity
    assert vu > 0.3


def test_vo_keeps_velocity_from_drifting_without_gps():
    dt = 0.1
    true_ve, true_vn = 2.0, 1.0
    rng = np.random.default_rng(42)

    ekf = ExtendedKalmanFilter(initial_velocity=(0.0, 0.0, 0.0))
    for _ in range(50):
        ekf.predict(dt)
        ekf.update_gps(rng.normal(0, 1), rng.normal(0, 1), 20 + rng.normal(0, 1))
    for _ in range(300):
        ekf.predict(dt)
        ekf.update_visual_odometry(
            true_ve + rng.normal(0, 0.3),
            true_vn + rng.normal(0, 0.3),
        )
    ve, vn, _ = ekf.velocity
    assert abs(ve - true_ve) < 1.0
    assert abs(vn - true_vn) < 1.0


def test_sensorsuite_has_vo_constants():
    assert SensorSuite.VO_NOISE_MPS == 0.3


def test_read_vo_returns_velocity():
    s = SensorSuite("test-vo", seed=42)
    r = s.read_visual_odometry([1.5, 0.5, 0.0])
    assert r is not None
    assert abs(r["v_east"] - 1.5) < 2.0
    assert abs(r["v_north"] - 0.5) < 2.0


def test_vo_loss_returns_none():
    s = SensorSuite("test-vo", seed=42)
    s.set_failure("vo_loss", enable=True)
    assert s.read_visual_odometry([1.0, 1.0, 0.0]) is None
    s.set_failure("vo_loss", enable=False)
    assert s.read_visual_odometry([1.0, 1.0, 0.0]) is not None


def test_health_includes_vo():
    s = SensorSuite("test-vo", seed=42)
    assert "vo_ok" in s.health()


def test_vehicle_readings_include_vo():
    v = VehicleSimulator("vo-veh-1")
    r = v.sensor_readings()
    assert "visual_odometry" in r


def test_vehicle_survives_gps_loss_with_vo():
    v = VehicleSimulator("vo-veh-2")
    v.command("navigate", {"x": 100, "y": 50, "z": 30})
    for _ in range(30):
        v.tick(0.1)
        v.estimated_state()
    v.set_sensor_failure("gps_loss", enable=True)
    for _ in range(200):
        v.tick(0.1)
        v.estimated_state()
    est = v.ekf.position
    truth = tuple(v.position)
    err = math.hypot(est[0] - truth[0], est[1] - truth[1])
    assert err < 15.0, f"VO-fused drift was {err:.1f}m"

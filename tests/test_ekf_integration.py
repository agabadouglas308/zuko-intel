"""
Integration tests: EKF wired into VehicleSimulator.

Proves that:
  - estimated_state() still returns the expected shape
  - The estimate tracks truth
  - Sensor failure degrades the estimate gracefully
  - Sensor recovery re-converges the estimate
  - Reset clears the filter
  - Long runs stay numerically bounded
"""
import math

from src.simulation.vehicle import VehicleSimulator


def _warm(v, n=30, dt=0.1):
    for _ in range(n):
        v.tick(dt)
        v.estimated_state()


def test_estimated_state_shape():
    v = VehicleSimulator("t-1")
    _warm(v, 5)
    s = v.estimated_state()
    for k in ("position", "heading", "sensor_health",
              "position_uncertainty_m", "altitude_uncertainty_m",
              "heading_uncertainty_deg"):
        assert k in s, f"missing {k}"
    assert set(s["position"].keys()) == {"x", "y", "z"}
    assert set(s["sensor_health"].keys()) == {"gps", "baro", "compass"}


def test_estimate_converges_at_rest():
    v = VehicleSimulator("t-2")
    _warm(v, 60)
    e, n, u = v.ekf.position
    # 60 updates at GPS σ=2 m → estimate should be well within 5 m
    assert abs(e) < 5.0
    assert abs(n) < 5.0
    assert abs(u) < 5.0


def test_estimate_tracks_after_takeoff():
    v = VehicleSimulator("t-3")
    v.command("takeoff", {"altitude": 20.0})
    for _ in range(200):
        v.tick(0.05)
        v.estimated_state()
    s = v.estimated_state()
    truth_z = v.position[2]
    est_z = s["position"]["z"]
    # Estimator should be within a couple meters of truth
    assert abs(est_z - truth_z) < 5.0


def test_gps_loss_grows_uncertainty():
    v = VehicleSimulator("t-4")
    v.command("navigate", {"x": 30, "y": 0, "z": 20})
    _warm(v, 30)
    baseline = v.ekf.position_uncertainty_m

    v.set_sensor_failure("gps_loss", enable=True)
    for _ in range(30):
        v.tick(0.1)
        v.estimated_state()
    after = v.ekf.position_uncertainty_m

    assert after > baseline
    s = v.estimated_state()
    assert s["sensor_health"]["gps"] is False


def test_gps_recovery_reconverges():
    v = VehicleSimulator("t-5")
    _warm(v, 20)

    v.set_sensor_failure("gps_loss", enable=True)
    for _ in range(30):
        v.tick(0.1)
        v.estimated_state()
    peaking = v.ekf.position_uncertainty_m

    v.set_sensor_failure("gps_loss", enable=False)
    for _ in range(40):
        v.tick(0.1)
        v.estimated_state()
    recovered = v.ekf.position_uncertainty_m
    assert recovered < peaking


def test_baro_loss_does_not_disturb_horizontal():
    v = VehicleSimulator("t-6")
    v.command("takeoff", {"altitude": 10.0})
    _warm(v, 30)
    h_before = v.ekf.position_uncertainty_m

    v.set_sensor_failure("baro_loss", enable=True)
    for _ in range(20):
        v.tick(0.1)
        v.estimated_state()
    h_after = v.ekf.position_uncertainty_m

    assert abs(h_after - h_before) < 2.0


def test_compass_loss_freezes_heading():
    v = VehicleSimulator("t-7")
    _warm(v, 20)
    h_before = v.ekf.heading
    v.set_sensor_failure("compass_loss", enable=True)
    for _ in range(20):
        v.tick(0.1)
        v.estimated_state()
    h_after = v.ekf.heading
    # No drift source in the model → heading holds its last value
    assert abs(h_after - h_before) < 5.0


def test_reset_clears_ekf():
    v = VehicleSimulator("t-8")
    v.command("navigate", {"x": 50, "y": 50, "z": 20})
    _warm(v, 30)
    assert v.ekf.position != (0.0, 0.0, 0.0)
    v.command("reset", {})
    assert v.ekf.position == (0.0, 0.0, 0.0)
    assert v.ekf.position_uncertainty_m > 4.0


def test_long_run_is_bounded():
    v = VehicleSimulator("t-9")
    for _ in range(500):
        v.tick(0.05)
        v.estimated_state()
    s = v.estimated_state()
    for k, val in s["position"].items():
        assert math.isfinite(val), f"{k} = {val}"
        assert abs(val) < 1000.0
    assert math.isfinite(v.ekf.position_uncertainty_m)
    assert v.ekf.position_uncertainty_m < 100.0


def test_ekf_covariance_stays_symmetric_in_sim():
    import numpy as np
    v = VehicleSimulator("t-10")
    v.command("navigate", {"x": 20, "y": 20, "z": 15})
    for _ in range(200):
        v.tick(0.05)
        v.estimated_state()
    assert np.allclose(v.ekf.P, v.ekf.P.T, atol=1e-9)
    assert np.all(np.diag(v.ekf.P) > 0)

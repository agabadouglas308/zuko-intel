"""
Tests for the 7-state Extended Kalman Filter.
"""
import math

import numpy as np
import pytest

from src.simulation.ekf import (
    ExtendedKalmanFilter,
    EKFConfig,
    _wrap_deg,
    I_E, I_N, I_U, I_VE, I_VN, I_VU, I_PSI, N_STATES,
)


# ---------------------------------------------------------------------------
# Angle wrapping
# ---------------------------------------------------------------------------

def test_wrap_deg_basic():
    assert _wrap_deg(0) == 0
    assert _wrap_deg(90) == 90
    assert _wrap_deg(-90) == -90
    assert _wrap_deg(180) == 180
    assert _wrap_deg(-180) == 180
    assert _wrap_deg(181) == -179


def test_wrap_deg_circular():
    assert _wrap_deg(359) == -1
    assert _wrap_deg(361) == 1
    assert _wrap_deg(-359) == 1


# ---------------------------------------------------------------------------
# Prediction
# ---------------------------------------------------------------------------

def test_predict_advances_position_by_velocity():
    f = ExtendedKalmanFilter(initial_position=(0, 0, 0), initial_velocity=(1.0, 0, 0))
    f.predict(dt=2.0)
    e, n, u = f.position
    # 1 m/s * 2 s = 2 m east
    assert abs(e - 2.0) < 1e-9
    assert abs(n - 0.0) < 1e-9
    assert abs(u - 0.0) < 1e-9


def test_predict_grows_uncertainty():
    f = ExtendedKalmanFilter()
    p0 = f.position_uncertainty_m
    f.predict(dt=1.0)
    p1 = f.position_uncertainty_m
    # Position variance should grow because velocity is uncertain
    # and we integrated velocity into position.
    assert p1 > p0


def test_predict_no_dt_does_nothing():
    f = ExtendedKalmanFilter(initial_velocity=(1.0, 0, 0))
    before = f.snapshot()
    f.predict(dt=0.0)
    after = f.snapshot()
    assert before["position"] == after["position"]


# ---------------------------------------------------------------------------
# GPS update
# ---------------------------------------------------------------------------

def test_gps_update_pulls_estimate_toward_measurement():
    f = ExtendedKalmanFilter(initial_position=(0, 0, 0))
    f.update_gps(10.0, 5.0, 2.0)
    e, n, u = f.position
    # With large initial uncertainty, the estimate should move most of
    # the way toward the measurement on the first update.
    assert 5.0 < e < 10.0
    assert 2.5 < n < 5.0
    assert 0.0 < u < 2.0


def test_gps_update_reduces_uncertainty():
    f = ExtendedKalmanFilter()
    p0 = f.position_uncertainty_m
    f.update_gps(0, 0, 0)
    p1 = f.position_uncertainty_m
    assert p1 < p0


def test_gps_update_dampens_outlier():
    """
    A wild GPS outlier after warmup should move the estimate by
    substantially less than the outlier itself.

    Important: the Kalman filter *dampens* outliers, it does not
    *reject* them. Without an explicit chi-squared NIS gate, a 100 m
    outlier moves the estimate by gain * 100, which at the steady
    state here is roughly 20-25 m per axis.

    A naive filter would snap fully to the outlier. This test proves
    the filter's gain is well below 1, so the estimate remains useful
    in the presence of a transient spike.

    Explicit outlier rejection (chi-squared gate) is a later-phase
    addition; this test documents the current, expected behavior.
    """
    f = ExtendedKalmanFilter()
    for _ in range(100):
        f.update_gps(0.0, 0.0, 0.0)
        f.predict(dt=0.1)
    before = f.position
    f.update_gps(100.0, 100.0, 100.0)   # wild outlier
    after = f.position
    moved = math.sqrt(sum((a - b) ** 2 for a, b in zip(after, before)))
    # Naive would be sqrt(3) * 100 ≈ 173 m. Assert we moved well under
    # half that — the filter is doing its job.
    assert moved < 60.0, (
        f"outlier moved estimate by {moved:.2f} m — filter gain too high"
    )


# ---------------------------------------------------------------------------
# Barometer update
# ---------------------------------------------------------------------------

def test_baro_update_only_affects_altitude():
    f = ExtendedKalmanFilter(initial_position=(10, 20, 5))
    f.update_baro(15.0)
    e, n, u = f.position
    # Horizontal should be unchanged (no coupling to baro)
    assert abs(e - 10.0) < 1e-6
    assert abs(n - 20.0) < 1e-6
    # Vertical pulled toward 15
    assert 5.0 < u < 15.0


# ---------------------------------------------------------------------------
# Compass update
# ---------------------------------------------------------------------------

def test_compass_update_pulls_heading():
    f = ExtendedKalmanFilter(initial_heading=0.0)
    f.update_compass(45.0)
    assert 0.0 < f.heading < 45.0


def test_compass_handles_wraparound():
    """
    Predicted 1°, measured 359°. The correction should be small and
    negative (about -2°), not a 358° yank.
    """
    f = ExtendedKalmanFilter(initial_heading=1.0)
    f.update_compass(359.0)
    # Should stay near 0/360, not fly off
    h = f.heading
    # Normalize to [-180, 180] for the check
    h = _wrap_deg(h)
    # Either slightly negative or slightly positive near zero
    assert abs(h) < 5.0, f"heading drifted to {h}"


def test_compass_wraparound_other_side():
    f = ExtendedKalmanFilter(initial_heading=359.0)
    f.update_compass(1.0)
    h = _wrap_deg(f.heading)
    assert abs(h) < 5.0


# ---------------------------------------------------------------------------
# Fault tolerance
# ---------------------------------------------------------------------------

def test_gps_loss_dead_reckons():
    """
    After GPS goes away, the filter should continue predicting from
    velocity. With no velocity in the state, it should hold position
    but its uncertainty should grow.
    """
    f = ExtendedKalmanFilter(initial_velocity=(2.0, 0, 0))
    # Establish a track with GPS
    for _ in range(10):
        f.predict(dt=0.1)
        f.update_gps(f.position[0] + 0.2, f.position[1], f.position[2])
    p_tracked = f.position_uncertainty_m

    # GPS fails. Predict only.
    for _ in range(20):
        f.predict(dt=0.1)

    assert f.position_uncertainty_m > p_tracked
    # Position should have advanced roughly 2 m/s * 2 s = 4 m
    assert f.position[0] > 1.0


def test_baro_only_gives_growing_uncertainty_when_lost():
    f = ExtendedKalmanFilter()
    for _ in range(5):
        f.predict(dt=0.1)
        f.update_baro(5.0)
    u_tracked = f.altitude_uncertainty_m
    for _ in range(20):
        f.predict(dt=0.1)
    assert f.altitude_uncertainty_m > u_tracked


# ---------------------------------------------------------------------------
# Numerical hygiene
# ---------------------------------------------------------------------------

def test_covariance_stays_symmetric():
    f = ExtendedKalmanFilter()
    for i in range(50):
        f.predict(dt=0.05)
        f.update_gps(float(i) * 0.1, 0.0, 0.0)
        f.update_baro(0.0)
        f.update_compass(float(i) % 360.0)
    assert np.allclose(f.P, f.P.T, atol=1e-9)


def test_covariance_diagonal_positive():
    f = ExtendedKalmanFilter()
    for _ in range(30):
        f.predict(dt=0.1)
        f.update_gps(0.0, 0.0, 0.0)
        f.update_baro(0.0)
        f.update_compass(0.0)
    assert np.all(np.diag(f.P) > 0)


def test_estimate_error_shrinks_with_updates():
    """
    Simulate a vehicle moving at constant velocity with a biased GPS.
    After the warmup, the filter error should be smaller than the raw
    GPS error.
    """
    rng = np.random.default_rng(42)
    true_velocity = (1.0, 0.5, 0.0)
    f = ExtendedKalmanFilter(initial_velocity=(0, 0, 0))
    dt = 0.1
    truth = np.array([0.0, 0.0, 0.0])
    errors = []
    for step in range(200):
        truth += np.array(true_velocity) * dt
        f.predict(dt=dt)
        noisy = truth + rng.normal(0, 1.0, size=3)
        f.update_gps(*noisy)
        if step > 50:
            err = np.linalg.norm(np.array(f.position) - truth)
            errors.append(err)
    # After warmup, mean error should be well below the 1-sigma GPS noise
    assert np.mean(errors) < 1.0, f"mean error {np.mean(errors):.3f} too high"


# ---------------------------------------------------------------------------
# Reset
# ---------------------------------------------------------------------------

def test_reset_clears_state_and_covariance():
    f = ExtendedKalmanFilter()
    f.predict(dt=1.0)
    f.update_gps(10, 10, 10)
    f.reset(position=(5, 5, 5), heading=90)
    assert f.position == (5.0, 5.0, 5.0)
    assert f.heading == 90.0
    assert f.position_uncertainty_m > 4.0   # back to prior

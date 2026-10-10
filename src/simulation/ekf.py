"""
Extended Kalman Filter for vehicle state estimation.

State vector (7D):
    x = [e, n, u, ve, vn, vu, psi]
      e, n, u   = position (east, north, up) in meters
      ve, vn, vu = velocity in m/s
      psi       = heading in degrees (0 = north, clockwise)

Motion model: constant velocity. The filter assumes velocity is
roughly constant over short dt and lets process noise absorb the
rest. This is the standard choice for a companion-computer EKF that
does NOT have direct access to accelerometer data.

Measurement models (all linear):
    GPS     : observes (e, n, u)
    Baro    : observes (u)
    Compass : observes (psi), with circular innovation wrapping

Why EKF and not just KF: the state transition and all measurement
functions are linear in this formulation, so this is technically a
plain Kalman Filter. It is named EKF for two reasons:
  1. The heading state uses a wrapped innovation, which is a
     non-linear operation on the residual.
  2. If we later swap the motion model for a coordinated-turn or
     add a magnetometer bias state, the Jacobians become non-trivial.
The interface is identical either way.

This module is pure. It does not touch the simulator, the sensors,
or the database. It is testable with synthetic data alone.
"""
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


# ---------------------------------------------------------------------------
# Index helpers — makes the code self-documenting
# ---------------------------------------------------------------------------

I_E, I_N, I_U, I_VE, I_VN, I_VU, I_PSI = range(7)
N_STATES = 7


def _wrap_deg(angle: float) -> float:
    """
    Wrap an angle in degrees to (-180, 180].

    Both +180 and -180 map to +180. This convention keeps the boundary
    on the positive side, which matches compass heading display.
    """
    a = angle % 360.0
    if a > 180.0:
        a -= 360.0
    return a


@dataclass
class EKFConfig:
    # Process noise — how much we trust the motion model. Higher means
    # we expect the velocity to change faster than constant-velocity.
    q_position: float = 0.05          # m² / s (std dev growth per second)
    q_velocity: float = 0.5           # m² / s³
    q_heading: float = 0.5            # deg² / s

    # Measurement noise — should match the SensorSuite defaults when
    # this is used inside VehicleSimulator.
    r_gps_horizontal: float = 2.0     # meters
    r_gps_vertical: float = 3.0       # meters
    r_baro: float = 0.5               # meters
    r_compass: float = 1.5            # degrees

    # Visual odometry — provides horizontal velocity without GPS.
    r_vo: float = 0.3                 # m/s
    r_vo_vertical: float = 0.5        # m/s

    # Initial uncertainty — deliberately large so the first
    # measurements dominate the estimate.
    p0_position: float = 25.0         # m²
    p0_velocity: float = 4.0          # (m/s)²
    p0_heading: float = 30.0          # deg²


class ExtendedKalmanFilter:
    """
    A 7-state EKF specialized for position, velocity, and heading.
    """

    def __init__(
        self,
        config: Optional[EKFConfig] = None,
        initial_position: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        initial_velocity: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        initial_heading: float = 0.0,
    ):
        self.cfg = config or EKFConfig()

        self.x = np.zeros(N_STATES, dtype=float)
        self.x[I_E], self.x[I_N], self.x[I_U] = initial_position
        self.x[I_VE], self.x[I_VN], self.x[I_VU] = initial_velocity
        self.x[I_PSI] = initial_heading

        # Initial covariance — diagonal with the configured seeds
        self.P = np.diag([
            self.cfg.p0_position,
            self.cfg.p0_position,
            self.cfg.p0_position,
            self.cfg.p0_velocity,
            self.cfg.p0_velocity,
            self.cfg.p0_velocity,
            self.cfg.p0_heading,
        ])

        self._last_dt: float = 0.0
        self._last_update_errors: Dict[str, float] = {}

    # ------------------------------------------------------------------
    # Prediction
    # ------------------------------------------------------------------
    def predict(self, dt: float) -> None:
        """
        Advance the state by `dt` seconds using a constant-velocity model.
        """
        if dt <= 0.0:
            return
        self._last_dt = dt

        # State transition matrix F (constant velocity)
        F = np.eye(N_STATES)
        F[I_E, I_VE] = dt
        F[I_N, I_VN] = dt
        F[I_U, I_VU] = dt
        # psi is persistent (no rotation rate state)

        # Process noise matrix Q — tuned so position variance grows
        # slowly while velocity variance grows faster (acceleration
        # is unmodeled).
        q_pos = self.cfg.q_position * dt
        q_vel = self.cfg.q_velocity * dt
        q_psi = self.cfg.q_heading * dt
        Q = np.diag([q_pos, q_pos, q_pos, q_vel, q_vel, q_vel, q_psi])

        # Propagate
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + Q

    # ------------------------------------------------------------------
    # Update steps (each is a linear observation of a subset of states)
    # ------------------------------------------------------------------
    def update_gps(self, e: float, n: float, u: float) -> None:
        """Fuse a GPS fix. Observes (e, n, u)."""
        H = np.zeros((3, N_STATES))
        H[0, I_E] = 1.0
        H[1, I_N] = 1.0
        H[2, I_U] = 1.0

        R = np.diag([
            self.cfg.r_gps_horizontal ** 2,
            self.cfg.r_gps_horizontal ** 2,
            self.cfg.r_gps_vertical ** 2,
        ])

        z = np.array([e, n, u], dtype=float)
        self._apply_update(z, H, R, label="gps")

    def update_baro(self, altitude_m: float) -> None:
        """Fuse a barometer reading. Observes (u)."""
        H = np.zeros((1, N_STATES))
        H[0, I_U] = 1.0
        R = np.array([[self.cfg.r_baro ** 2]])
        z = np.array([altitude_m], dtype=float)
        self._apply_update(z, H, R, label="baro")

    def update_compass(self, heading_deg: float) -> None:
        """
        Fuse a compass reading. Observes (psi).

        The innovation is wrapped to (-180, 180] so a measurement of
        359° with a predicted 1° produces a 2° correction, not 358°.
        """
        H = np.zeros((1, N_STATES))
        H[0, I_PSI] = 1.0
        R = np.array([[self.cfg.r_compass ** 2]])

        predicted = float(self.x[I_PSI])
        innovation = _wrap_deg(heading_deg - predicted)

        # Standard Kalman update, with the wrapped innovation
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + (K @ np.array([innovation]))
        # Joseph form for numerical stability
        I_KH = np.eye(N_STATES) - K @ H
        self.P = I_KH @ self.P @ I_KH.T + K @ R @ K.T

        # Keep heading in (-180, 180]
        self.x[I_PSI] = _wrap_deg(float(self.x[I_PSI]))

        self._last_update_errors["compass"] = float(innovation)

    def update_visual_odometry(
        self,
        v_east: float,
        v_north: float,
        v_up: Optional[float] = None,
    ) -> None:
        """
        Fuse a velocity estimate from visual odometry.

        Observes (v_east, v_north) and optionally v_up. This is the key
        measurement during GPS denial — without it, the EKF falls back
        to a constant-velocity prediction and drifts.
        """
        if v_up is None:
            H = np.zeros((2, N_STATES))
            H[0, I_VE] = 1.0
            H[1, I_VN] = 1.0
            R = np.diag([self.cfg.r_vo ** 2, self.cfg.r_vo ** 2])
            z = np.array([v_east, v_north], dtype=float)
        else:
            H = np.zeros((3, N_STATES))
            H[0, I_VE] = 1.0
            H[1, I_VN] = 1.0
            H[2, I_VU] = 1.0
            R = np.diag([
                self.cfg.r_vo ** 2,
                self.cfg.r_vo ** 2,
                self.cfg.r_vo_vertical ** 2,
            ])
            z = np.array([v_east, v_north, v_up], dtype=float)

        self._apply_update(z, H, R, label="visual_odometry")

    def _apply_update(
        self,
        z: np.ndarray,
        H: np.ndarray,
        R: np.ndarray,
        label: str = "",
    ) -> None:
        """Standard linear Kalman update with Joseph-form covariance."""
        predicted = H @ self.x
        innovation = z - predicted
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)

        self.x = self.x + (K @ innovation)

        # Joseph form keeps P symmetric positive-definite under
        # numerical roundoff.
        I_KH = np.eye(N_STATES) - K @ H
        self.P = I_KH @ self.P @ I_KH.T + K @ R @ K.T

        if label:
            self._last_update_errors[label] = float(np.linalg.norm(innovation))

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------
    @property
    def position(self) -> Tuple[float, float, float]:
        return (float(self.x[I_E]), float(self.x[I_N]), float(self.x[I_U]))

    @property
    def velocity(self) -> Tuple[float, float, float]:
        return (float(self.x[I_VE]), float(self.x[I_VN]), float(self.x[I_VU]))

    @property
    def heading(self) -> float:
        return float(self.x[I_PSI])

    @property
    def position_uncertainty_m(self) -> float:
        """
        1-sigma horizontal position uncertainty, in meters. This is the
        sqrt of the trace of the 2x2 horizontal block of P.
        """
        return float(math.sqrt(self.P[I_E, I_E] + self.P[I_N, I_N]))

    @property
    def altitude_uncertainty_m(self) -> float:
        return float(math.sqrt(self.P[I_U, I_U]))

    @property
    def heading_uncertainty_deg(self) -> float:
        return float(math.sqrt(self.P[I_PSI, I_PSI]))

    def snapshot(self) -> Dict[str, Any]:
        """Return the full filter state for logging or telemetry."""
        e, n, u = self.position
        ve, vn, vu = self.velocity
        return {
            "position": {"x": round(e, 3), "y": round(n, 3), "z": round(u, 3)},
            "velocity": {"x": round(ve, 3), "y": round(vn, 3), "z": round(vu, 3)},
            "heading": round(self.heading, 2),
            "position_uncertainty_m": round(self.position_uncertainty_m, 3),
            "altitude_uncertainty_m": round(self.altitude_uncertainty_m, 3),
            "heading_uncertainty_deg": round(self.heading_uncertainty_deg, 3),
            "last_dt": round(self._last_dt, 4),
        }

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------
    def reset(
        self,
        position: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        velocity: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        heading: float = 0.0,
    ) -> None:
        self.x = np.zeros(N_STATES, dtype=float)
        self.x[I_E], self.x[I_N], self.x[I_U] = position
        self.x[I_VE], self.x[I_VN], self.x[I_VU] = velocity
        self.x[I_PSI] = heading
        self.P = np.diag([
            self.cfg.p0_position,
            self.cfg.p0_position,
            self.cfg.p0_position,
            self.cfg.p0_velocity,
            self.cfg.p0_velocity,
            self.cfg.p0_velocity,
            self.cfg.p0_heading,
        ])
        self._last_dt = 0.0
        self._last_update_errors.clear()

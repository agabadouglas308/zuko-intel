"""
Realistic sensor models.

The simulator's true state is perfect. The SensorSuite sits on top and
produces what a real sensor stack would see: noise, slowly drifting bias,
and configurable failures.
"""

import random
from typing import Dict, List, Optional


class SensorSuite:
    # Default std dev for GPS horizontal noise (meters)
    GPS_NOISE_M = 2.0
    GPS_VERTICAL_NOISE_M = 3.0
    # Random-walk drift per second (meters)
    GPS_DRIFT_MPS = 0.05
    # Bias bounds
    GPS_BIAS_LIMIT_M = 5.0

    BARO_NOISE_M = 0.5
    BARO_DRIFT_MPS = 0.02
    BARO_BIAS_LIMIT_M = 3.0

    COMPASS_NOISE_DEG = 1.5
    COMPASS_DRIFT_DEGPS = 0.01
    COMPASS_BIAS_LIMIT_DEG = 15.0

    # Visual odometry — camera-based velocity estimator (optical flow / VIO)
    VO_NOISE_MPS = 0.3
    VO_DRIFT_MPSPS = 0.005
    VO_BIAS_LIMIT_MPS = 1.0

    def __init__(self, vehicle_id: str, seed: Optional[int] = None):
        self.vehicle_id = vehicle_id
        self.rng = random.Random(seed)

        # Drifting biases (random walk)
        self.gps_bias_x: float = 0.0
        self.gps_bias_y: float = 0.0
        self.baro_bias_m: float = 0.0
        self.compass_bias_deg: float = 0.0

        # Failure flags
        self.gps_failed = False
        self.baro_failed = False
        self.compass_failed = False
        self.vo_failed = False

        # Visual odometry drift bias (random walk)
        self.vo_bias_east: float = 0.0
        self.vo_bias_north: float = 0.0

        # Live sample counter (for optional fading)
        self.samples: int = 0

    # ------------------------------------------------------------------
    # Advance the random-walk biases
    # ------------------------------------------------------------------
    def tick(self, dt: float):
        if dt <= 0 or dt > 5.0:
            return
        self.samples += 1

        self.gps_bias_x += self.rng.gauss(0, self.GPS_DRIFT_MPS * dt)
        self.gps_bias_y += self.rng.gauss(0, self.GPS_DRIFT_MPS * dt)
        self.gps_bias_x = max(-self.GPS_BIAS_LIMIT_M, min(self.GPS_BIAS_LIMIT_M, self.gps_bias_x))
        self.gps_bias_y = max(-self.GPS_BIAS_LIMIT_M, min(self.GPS_BIAS_LIMIT_M, self.gps_bias_y))

        self.baro_bias_m += self.rng.gauss(0, self.BARO_DRIFT_MPS * dt)
        self.baro_bias_m = max(-self.BARO_BIAS_LIMIT_M, min(self.BARO_BIAS_LIMIT_M, self.baro_bias_m))

        self.compass_bias_deg += self.rng.gauss(0, self.COMPASS_DRIFT_DEGPS * dt)
        self.compass_bias_deg = max(-self.COMPASS_BIAS_LIMIT_DEG, min(self.COMPASS_BIAS_LIMIT_DEG, self.compass_bias_deg))

        self.vo_bias_east += self.rng.gauss(0, self.VO_DRIFT_MPSPS * dt)
        self.vo_bias_north += self.rng.gauss(0, self.VO_DRIFT_MPSPS * dt)
        self.vo_bias_east = max(-self.VO_BIAS_LIMIT_MPS, min(self.VO_BIAS_LIMIT_MPS, self.vo_bias_east))
        self.vo_bias_north = max(-self.VO_BIAS_LIMIT_MPS, min(self.VO_BIAS_LIMIT_MPS, self.vo_bias_north))

    # ------------------------------------------------------------------
    # Sensor reads
    # ------------------------------------------------------------------
    def read_gps(self, true_pos: List[float]) -> Optional[Dict]:
        if self.gps_failed:
            return None
        nx = self.rng.gauss(0, self.GPS_NOISE_M) + self.gps_bias_x
        ny = self.rng.gauss(0, self.GPS_NOISE_M) + self.gps_bias_y
        nz = self.rng.gauss(0, self.GPS_VERTICAL_NOISE_M)
        return {
            "x": true_pos[0] + nx,
            "y": true_pos[1] + ny,
            "z": true_pos[2] + nz,
            "fix": 3,
        }

    def read_barometer(self, true_alt: float) -> Optional[Dict]:
        if self.baro_failed:
            return None
        noise = self.rng.gauss(0, self.BARO_NOISE_M) + self.baro_bias_m
        return {"altitude_m": true_alt + noise}

    def read_compass(self, true_heading: float) -> Optional[Dict]:
        if self.compass_failed:
            return None
        noise = self.rng.gauss(0, self.COMPASS_NOISE_DEG) + self.compass_bias_deg
        return {"heading_deg": (true_heading + noise) % 360.0}

    def read_visual_odometry(self, true_velocity: list) -> Optional[Dict]:
        """Noisy velocity estimate from visual odometry."""
        if self.vo_failed:
            return None
        ve = true_velocity[0] + self.rng.gauss(0, self.VO_NOISE_MPS) + self.vo_bias_east
        vn = true_velocity[1] + self.rng.gauss(0, self.VO_NOISE_MPS) + self.vo_bias_north
        return {"v_east": ve, "v_north": vn}

    # ------------------------------------------------------------------
    # Failure injection
    # ------------------------------------------------------------------
    def set_failure(self, mode: str, enable: bool = True) -> Dict:
        if mode == "gps_loss":
            self.gps_failed = enable
        elif mode == "baro_loss":
            self.baro_failed = enable
        elif mode == "compass_loss":
            self.compass_failed = enable
        elif mode == "baro_drift":
            self.baro_bias_m = 8.0 if enable else 0.0
        elif mode == "compass_error":
            self.compass_bias_deg = 45.0 if enable else 0.0
        elif mode == "vo_loss":
            self.vo_failed = enable
        else:
            return {"ok": False, "error": f"Unknown failure mode: {mode}"}
        return {
            "ok": True,
            "gps_failed": self.gps_failed,
            "baro_failed": self.baro_failed,
            "compass_failed": self.compass_failed,
            "baro_bias_m": self.baro_bias_m,
            "compass_bias_deg": self.compass_bias_deg,
        }

    def health(self) -> Dict:
        return {
            "gps_ok": not self.gps_failed,
            "baro_ok": not self.baro_failed,
            "compass_ok": not self.compass_failed,
            "vo_ok": not self.vo_failed,
            "gps_bias_x": round(self.gps_bias_x, 3),
            "gps_bias_y": round(self.gps_bias_y, 3),
            "baro_bias_m": round(self.baro_bias_m, 3),
            "compass_bias_deg": round(self.compass_bias_deg, 3),
        }

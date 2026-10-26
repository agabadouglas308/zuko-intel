from src.simulation.sensors import SensorSuite
from src.simulation.ekf import ExtendedKalmanFilter, EKFConfig
import time
import math
from collections import deque
from typing import Optional, Dict, Any, List


class VehicleSimulator:
    """
    Lightweight kinematic quadcopter simulator.
    No physics engine - just linear interpolation and simple battery model.
    """

    def __init__(self, vehicle_id: str, home: tuple = (0.0, 0.0, 0.0), name: str = None):
        self.vehicle_id = vehicle_id
        self.name = name or vehicle_id
        self.home = list(home)

        # State
        self.position = list(home)
        self.velocity = [0.0, 0.0, 0.0]
        self.heading = 0.0          # degrees, 0 = North
        self.battery = 100.0        # percent
        self.status = "idle"        # idle, takeoff, flying, hovering, landing, landed, failed
        self.target = None
        self.last_tick = time.time()

        # Health flags
        self.gps_ok = True
        self.motor_ok = True

        # Weather (populated externally). Expected keys:
        #   wind_north_mps, wind_east_mps, temperature_c
        self.weather = None
        # Fraction of wind speed that actually translates to positional drift.
        self.wind_drift_factor = 0.15

        # Sensor suite (noise, drift, failures)
        import hashlib as _hashlib
        _seed = int(_hashlib.md5(self.vehicle_id.encode()).hexdigest()[:8], 16)
        self.sensors = SensorSuite(self.vehicle_id, seed=_seed)

        # Extended Kalman Filter for state estimation.
        # Initial covariance is seeded from the sensor suite's actual
        # noise parameters so the filter's confidence matches reality.
        self.ekf = ExtendedKalmanFilter(
            config=EKFConfig(
                r_gps_horizontal=float(SensorSuite.GPS_NOISE_M),
                r_gps_vertical=float(SensorSuite.GPS_VERTICAL_NOISE_M),
                r_baro=float(SensorSuite.BARO_NOISE_M),
                r_compass=float(SensorSuite.COMPASS_NOISE_DEG),
            ),
            initial_position=(self.position[0], self.position[1], self.position[2]),
            initial_velocity=(0.0, 0.0, 0.0),
            initial_heading=self.heading,
        )

        # Fleet capabilities — assigned at creation, persisted to DB
        self.capabilities = {
            "mobility": "quadcopter",
            "has_altitude_control": True,
            "has_heading_control": True,
            "can_hover": True,
            "mission_types": ["inspect", "patrol", "search", "deliver",
                              "perimeter", "grid_scan", "waypoint_list",
                              "survey", "response"],
            "max_horizontal_mps": 15.0,
            "max_climb_mps": 4.0,
            "max_turn_rate_dps": 120.0,
            "max_flight_time_s": 1200,
            "max_payload_kg": 0.5,
            "battery_capacity_wh": 100.0,
            "sensors": ["camera", "gps", "imu"],
            "actuators": ["light", "speaker"],
            "health_signals": ["gps", "imu", "motor", "battery"],
        }

        # Filtered estimate state (persists across ticks)
        self._prev_estimate = None

        # Most recent effector fired (Phase 7 — for tests + telemetry)
        self.last_effector: Optional[Dict[str, Any]] = None

        # Phase 10.4 — rolling telemetry history.
        # Bounded deque of {ts, telemetry_snapshot}. Lets the ground
        # station reconcile after a link outage by asking for
        # everything since a given timestamp.
        self.telemetry_history: deque = deque(maxlen=3000)
        # Cadence is measured in SIMULATED time, not wall time. This
        # lets tests drive many ticks without sleeping, and lets a
        # fast-forwarded sim produce proportional snapshots.
        self._sim_time_since_snapshot: float = 0.0
        self.telemetry_snapshot_interval_s: float = 0.5

        # Parameters
        self.max_horiz_speed = 10.0   # m/s
        self.max_vert_speed = 3.0     # m/s
        self.arrival_threshold = 0.5  # meters

        # Battery drain rates (percent per second)
        self.drain_idle = 0.0
        self.drain_takeoff = 0.15
        self.drain_flying = 0.05
        self.drain_hovering = 0.03
        self.drain_landing = 0.03

    def tick(self, dt: float):
        if dt <= 0:
            return
        # Update last_tick BEFORE clamping. If a stalled event loop (slow
        # external call, debugger pause) produces a huge dt and we simply
        # return, last_tick stays stale: every later tick also looks huge
        # and the vehicle freezes forever. Clamp the step instead.
        self.last_tick = time.time()
        dt = min(dt, 0.5)

        # Advance sensor bias random-walks
        self.sensors.tick(dt)

        # Advance the EKF prediction step using the last known velocity
        self.ekf.predict(dt)

        # Phase 10.4 — record a telemetry snapshot at a fixed cadence,
        # measured in simulated seconds.
        self._sim_time_since_snapshot += dt
        if self._sim_time_since_snapshot >= self.telemetry_snapshot_interval_s:
            self._sim_time_since_snapshot = 0.0
            self.telemetry_history.append({
                "ts": time.time(),
                "position": {
                    "x": round(self.position[0], 3),
                    "y": round(self.position[1], 3),
                    "z": round(self.position[2], 3),
                },
                "velocity": {
                    "x": round(self.velocity[0], 3),
                    "y": round(self.velocity[1], 3),
                    "z": round(self.velocity[2], 3),
                },
                "heading": round(self.heading, 2),
                "battery": round(self.battery, 2),
                "status": self.status,
                "gps_ok": self.gps_ok,
                "motor_ok": self.motor_ok,
            })

        # 0. Weather effects
        cold_factor = 1.0
        if self.weather is not None:
            temp_c = self.weather.get("temperature_c", 20.0)
            # Li-Po capacity loss below 20C: ~1% extra drain per degree C
            if temp_c < 20.0:
                cold_factor = 1.0 + min((20.0 - temp_c) * 0.01, 0.8)   # cap at +80%

        # 1. Battery drain
        if self.status == "takeoff":
            self.battery -= self.drain_takeoff * cold_factor * dt
        elif self.status == "flying":
            self.battery -= self.drain_flying * cold_factor * dt
        elif self.status in ("hovering", "landing"):
            self.battery -= self.drain_hovering * cold_factor * dt
        else:
            self.battery -= self.drain_idle * dt
        self.battery = max(0.0, self.battery)

        # 2. Battery depletion failsafe
        if self.battery <= 0 and self.status not in ("idle", "landed", "failed"):
            self.status = "failed"
            self.velocity = [0.0, 0.0, 0.0]
            return

        # 3. Motor failure: fall
        if not self.motor_ok:
            self.status = "failed"
            self.velocity = [0.0, 0.0, -5.0]
            self.position[2] = max(0.0, self.position[2] + self.velocity[2] * dt)
            return

        # 4. Move toward target
        if self.target is not None and self.status in ("takeoff", "flying", "landing"):
            dx = self.target[0] - self.position[0]
            dy = self.target[1] - self.position[1]
            dz = self.target[2] - self.position[2]
            dist_h = math.sqrt(dx * dx + dy * dy)
            dist_v = abs(dz)

            # Horizontal movement
            if dist_h > self.arrival_threshold:
                step_h = min(self.max_horiz_speed * dt, dist_h)
                self.position[0] += (dx / dist_h) * step_h
                self.position[1] += (dy / dist_h) * step_h
                self.heading = math.degrees(math.atan2(dy, dx)) % 360
                self.velocity[0] = (dx / dist_h) * self.max_horiz_speed
                self.velocity[1] = (dy / dist_h) * self.max_horiz_speed
            else:
                self.position[0] = self.target[0]
                self.position[1] = self.target[1]
                self.velocity[0] = 0.0
                self.velocity[1] = 0.0

            # Vertical movement
            if dist_v > self.arrival_threshold:
                step_v = min(self.max_vert_speed * dt, dist_v)
                sign = 1.0 if dz > 0 else -1.0
                self.position[2] += sign * step_v
                self.velocity[2] = sign * self.max_vert_speed
            else:
                self.position[2] = self.target[2]
                self.velocity[2] = 0.0

            # Wind drift (applies whenever airborne and executing)
            if self.weather is not None and self.status in ("takeoff", "flying", "hovering"):
                wn = float(self.weather.get("wind_north_mps", 0.0))
                we = float(self.weather.get("wind_east_mps", 0.0))
                # Simulator: x = east, y = north
                self.position[0] += we * self.wind_drift_factor * dt
                self.position[1] += wn * self.wind_drift_factor * dt

            # Arrival check
            arrived = (
                abs(self.position[0] - self.target[0]) < self.arrival_threshold
                and abs(self.position[1] - self.target[1]) < self.arrival_threshold
                and abs(self.position[2] - self.target[2]) < self.arrival_threshold
            )
            if arrived:
                if self.status in ("takeoff", "flying"):
                    self.status = "hovering"
                elif self.status == "landing":
                    self.status = "landed"
                    self.velocity = [0.0, 0.0, 0.0]

        elif self.status == "hovering":
            self.velocity = [0.0, 0.0, 0.0]

    def command(self, cmd: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params = params or {}

        if self.status == "failed":
            return {"ok": False, "error": "Vehicle has failed. Reset required."}

        if cmd == "takeoff":
            alt = float(params.get("altitude", 10.0))
            self.target = [self.home[0], self.home[1], alt]
            self.status = "takeoff"
            return {"ok": True, "status": self.status, "target": self.target}

        if cmd == "navigate":
            x = float(params.get("x", 0.0))
            y = float(params.get("y", 0.0))
            z = float(params.get("z", 10.0))
            self.target = [x, y, z]
            self.status = "flying"
            return {"ok": True, "status": self.status, "target": self.target}

        if cmd == "hover":
            self.target = list(self.position)
            self.status = "hovering"
            return {"ok": True, "status": self.status}

        if cmd == "land":
            self.target = [self.position[0], self.position[1], 0.0]
            self.status = "landing"
            return {"ok": True, "status": self.status, "target": self.target}

        if cmd == "rtl":
            self.target = [self.home[0], self.home[1], self.position[2]]
            self.status = "flying"
            return {"ok": True, "status": self.status, "target": self.target,
                    "note": "RTL: navigate to home. Issue 'land' after arrival."}

        if cmd == "abort":
            self.target = [self.position[0], self.position[1], 0.0]
            self.status = "landing"
            return {"ok": True, "status": self.status}

        # Effector commands (Phase 7) — the simulator records what was
        # fired, but does not simulate the physical effect. Real
        # backends will.
        EFFECTOR_COMMANDS = {
            "rf_jam", "gnss_spoof", "protocol_takeover",
            "laser_dazzle", "hpm", "net_capture",
            "non_kinetic_intercept", "kinetic_intercept",
            "warn_acoustic", "warn_visual",
        }
        if cmd in EFFECTOR_COMMANDS:
            self.last_effector = {
                "id": cmd,
                "parameters": params or {},
                "timestamp": time.time(),
            }
            return {
                "ok": True,
                "status": self.status,
                "effector": cmd,
                "note": "simulator recorded effector (physical effect not simulated)",
            }

        if cmd == "reset":
            self.position = list(self.home)
            self.velocity = [0.0, 0.0, 0.0]
            self.heading = 0.0
            self.battery = 100.0
            self.status = "idle"
            self.target = None
            self.gps_ok = True
            self.motor_ok = True
            # Reset the EKF to the vehicle's home state
            if hasattr(self, "ekf"):
                self.ekf.reset(
                    position=(self.home[0], self.home[1], self.home[2]),
                    velocity=(0.0, 0.0, 0.0),
                    heading=0.0,
                )
            return {"ok": True, "status": self.status}

        return {"ok": False, "error": f"Unknown command: {cmd}"}

    def set_failure(self, mode: str, enable: bool = True) -> Dict[str, Any]:
        if mode == "gps_loss":
            self.gps_ok = not enable
        elif mode == "motor_failure":
            self.motor_ok = not enable
        elif mode == "battery_drop":
            # Debug mode: set battery to a specific value to test fail-safes
            # enable=True drops to 8%; enable=False restores to 100%
            self.battery = 100.0 if not enable else 8.0
        else:
            return {"ok": False, "error": f"Unknown failure mode: {mode}"}
        return {"ok": True, "gps_ok": self.gps_ok, "motor_ok": self.motor_ok, "battery": self.battery}

    def telemetry(self) -> Dict[str, Any]:
        return {
            "vehicle_id": self.vehicle_id,
            "timestamp": time.time(),
            "position": {
                "x": round(self.position[0], 3),
                "y": round(self.position[1], 3),
                "z": round(self.position[2], 3),
            },
            "velocity": {
                "x": round(self.velocity[0], 3),
                "y": round(self.velocity[1], 3),
                "z": round(self.velocity[2], 3),
            },
            "heading": round(self.heading, 2),
            "battery": round(self.battery, 2),
            "status": self.status,
            "target": self.target,
            "gps_ok": self.gps_ok,
            "motor_ok": self.motor_ok,
            "home": self.home,
        }

    # ------------------------------------------------------------------
    # Phase 10.4 — telemetry history retrieval
    # ------------------------------------------------------------------
    def telemetry_history_since(self, since_ts: float) -> List[Dict[str, Any]]:
        """Return all snapshots recorded after since_ts, oldest first."""
        return [s for s in self.telemetry_history if s["ts"] > since_ts]

    # ------------------------------------------------------------------
    # Sensor and estimation APIs
    # ------------------------------------------------------------------
    def sensor_readings(self):
        """Return one raw sample from each sensor (may include None if failed)."""
        return {
            "gps": self.sensors.read_gps(list(self.position)),
            "barometer": self.sensors.read_barometer(self.position[2]),
            "compass": self.sensors.read_compass(self.heading),
            "visual_odometry": self.sensors.read_visual_odometry(list(self.velocity)),
            "health": self.sensors.health(),
        }

    def estimated_state(self):
        """
        Fuse noisy sensor samples into a best-guess state using the EKF.

        Each update step is skipped when its sensor is unavailable, so
        the filter naturally dead-reckons through failures. The
        covariance grows while a sensor is missing and shrinks when
        it returns.

        The return shape is identical to the previous low-pass version,
        with three additions:
          - position_uncertainty_m: 1-sigma horizontal error
          - altitude_uncertainty_m: 1-sigma vertical error
          - heading_uncertainty_deg: 1-sigma heading error
        """
        readings = self.sensor_readings()
        gps = readings["gps"]
        baro = readings["barometer"]
        compass = readings["compass"]
        vo = readings["visual_odometry"]

        if gps is not None:
            self.ekf.update_gps(gps["x"], gps["y"], gps["z"])
        if baro is not None:
            self.ekf.update_baro(baro["altitude_m"])
        if compass is not None:
            self.ekf.update_compass(compass["heading_deg"])
        if vo is not None:
            self.ekf.update_visual_odometry(vo["v_east"], vo["v_north"])

        ex, ey, ez = self.ekf.position
        eh = self.ekf.heading

        return {
            "position": {"x": round(ex, 3), "y": round(ey, 3), "z": round(ez, 3)},
            "heading": round(eh, 2),
            "sensor_health": {
                "gps": gps is not None,
                "baro": baro is not None,
                "compass": compass is not None,
            },
            "position_uncertainty_m": round(self.ekf.position_uncertainty_m, 3),
            "altitude_uncertainty_m": round(self.ekf.altitude_uncertainty_m, 3),
            "heading_uncertainty_deg": round(self.ekf.heading_uncertainty_deg, 3),
        }
    def set_sensor_failure(self, mode: str, enable: bool = True):
        return self.sensors.set_failure(mode, enable)


    # ------------------------------------------------------------------
    # Persistence (DB serialization)
    # ------------------------------------------------------------------
    def to_db_dict(self):
        """Serialize current state to a dict matching the Vehicle model."""
        return {
            "id": self.vehicle_id,
            "name": self.name,
            "status": self.status,
            "home_x": float(self.home[0]),
            "home_y": float(self.home[1]),
            "home_z": float(self.home[2]),
            "pos_x": float(self.position[0]),
            "pos_y": float(self.position[1]),
            "pos_z": float(self.position[2]),
            "vel_x": float(self.velocity[0]),
            "vel_y": float(self.velocity[1]),
            "vel_z": float(self.velocity[2]),
            "heading": float(self.heading),
            "battery": float(self.battery),
            "gps_ok": 1 if self.gps_ok else 0,
            "motor_ok": 1 if self.motor_ok else 0,
            "target_x": float(self.target[0]) if self.target else None,
            "target_y": float(self.target[1]) if self.target else None,
            "target_z": float(self.target[2]) if self.target else None,
            "capabilities": self.capabilities,
        }

    @classmethod
    def from_db_dict(cls, data):
        """Rehydrate a VehicleSimulator from a DB row dict."""
        v = cls(
            data["id"],
            home=(data.get("home_x", 0.0), data.get("home_y", 0.0), data.get("home_z", 0.0)),
            name=data.get("name"),
        )
        v.position = [float(data.get("pos_x", 0.0)), float(data.get("pos_y", 0.0)), float(data.get("pos_z", 0.0))]
        v.velocity = [float(data.get("vel_x", 0.0)), float(data.get("vel_y", 0.0)), float(data.get("vel_z", 0.0))]
        v.heading = float(data.get("heading", 0.0))
        v.battery = float(data.get("battery", 100.0))
        v.status = data.get("status", "idle")
        v.gps_ok = bool(data.get("gps_ok", 1))
        v.motor_ok = bool(data.get("motor_ok", 1))
        if data.get("target_x") is not None:
            v.target = [
                float(data["target_x"]),
                float(data["target_y"]),
                float(data["target_z"]),
            ]
        if data.get("capabilities"):
            v.capabilities = dict(data["capabilities"])
        return v

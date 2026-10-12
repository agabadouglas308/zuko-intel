"""
MavlinkBackend — CommandBackend over MAVLink.

Speaks the standard MAVLink protocol to a flight controller or MAVLink
bridge. Works against:
    - the local MAVLinkVehicleBridge (loopback)
    - PX4 SITL
    - a real Pixhawk 6C / ArduPilot over UDP, serial, or CAN

The wire protocol is not simulated. Every command goes out as a real
MAVLink message; every telemetry value comes back from a real message.

Threading model:
    pymavlink is synchronous. We wrap it so the async interface stays
    clean:
      - open() runs the blocking constructor in an executor.
      - A background reader task pumps recv_match(blocking=False)
        every ~20 ms. Non-blocking on Linux, so the event loop stays
        responsive.
      - send_command() writes to the socket directly (non-blocking on
        send for UDP).

Action → MAVLink mapping:
    arm         → COMMAND_LONG ARM_DISARM param1=1
    disarm      → COMMAND_LONG ARM_DISARM param1=0
    takeoff     → COMMAND_LONG NAV_TAKEOFF, param7 = altitude
    navigate    → SET_POSITION_TARGET_LOCAL_NED (position-only)
    hover       → SET_POSITION_TARGET_LOCAL_NED at current position
    land        → COMMAND_LONG NAV_LAND
    rtl         → COMMAND_LONG NAV_RETURN_TO_LAUNCH
    abort       → COMMAND_LONG NAV_LAND (nearest available)

Coordinate frame:
    ZukoIntel uses local NED (x=east, y=north, z=up AGL).
    MAVLink uses NED (x=north, y=east, z=down).
    Conversion happens here — callers keep using the ZukoIntel frame.
"""
import asyncio
import logging
import time
from typing import Any, Dict, Optional

from src.agent_runtime.command_backend import CommandBackend, CommandBackendError

logger = logging.getLogger("agent.backend.mavlink")


# Coordinate frame and type mask for position-only control
_MAV_FRAME_LOCAL_NED = 1
_TYPE_MASK_POSITION_ONLY = 0x0FF8


class MavlinkBackend(CommandBackend):
    def __init__(
        self,
        connection_string: str,
        source_system: int = 255,
        source_component: int = 0,
        heartbeat_hz: float = 1.0,
        telemetry_timeout_s: float = 5.0,
    ):
        self.connection_string = connection_string
        self.source_system = source_system
        self.source_component = source_component
        self.heartbeat_hz = heartbeat_hz
        self.telemetry_timeout_s = telemetry_timeout_s

        self._mav = None
        self._reader_task: Optional[asyncio.Task] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._running = False

        # Latest telemetry, built up from incoming MAVLink messages.
        self._telemetry: Dict[str, Any] = {}
        self._telemetry_ts: float = 0.0

        # Track the target system/component once we see a heartbeat.
        self._target_system: Optional[int] = None
        self._target_component: Optional[int] = None

        # Counters for introspection
        self._commands_sent = 0
        self._messages_received = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def open(self) -> None:
        if self._running:
            return

        try:
            from pymavlink import mavutil
        except ImportError as e:
            raise CommandBackendError(
                "pymavlink not installed. Add it to requirements.txt."
            ) from e

        loop = asyncio.get_running_loop()
        try:
            self._mav = await loop.run_in_executor(
                None,
                lambda: mavutil.mavlink_connection(
                    self.connection_string,
                    source_system=self.source_system,
                    source_component=self.source_component,
                ),
            )
        except Exception as e:
            raise CommandBackendError(
                f"Failed to open MAVLink connection {self.connection_string}: {e}"
            ) from e

        self._running = True
        self._reader_task = asyncio.create_task(self._reader_loop())
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        logger.info("MAVLink backend opened on %s", self.connection_string)

    async def close(self) -> None:
        self._running = False
        for task in (self._reader_task, self._heartbeat_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._reader_task = None
        self._heartbeat_task = None
        if self._mav:
            try:
                self._mav.close()
            except Exception:
                pass
            self._mav = None
        logger.info("MAVLink backend closed")

    # ------------------------------------------------------------------
    # Background loops
    # ------------------------------------------------------------------
    async def _reader_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self._running:
            try:
                msg = await loop.run_in_executor(
                    None, self._recv_nonblocking,
                )
                if msg is not None:
                    self._ingest(msg)
            except Exception:
                logger.exception("MAVLink reader error")
            await asyncio.sleep(0.01)

    def _recv_nonblocking(self):
        """Called in an executor — must not block longer than ~50 ms."""
        try:
            return self._mav.recv_match(blocking=False)
        except Exception:
            return None

    async def _heartbeat_loop(self) -> None:
        from pymavlink import mavutil
        interval = 1.0 / max(self.heartbeat_hz, 0.1)
        while self._running:
            try:
                if self._mav is not None:
                    self._mav.mav.heartbeat_send(
                        mavutil.mavlink.MAV_TYPE_GCS,
                        mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                        0, 0, 0, 3,
                    )
            except Exception:
                logger.exception("Heartbeat send failed")
            await asyncio.sleep(interval)

    def _ingest(self, msg) -> None:
        """Fold a MAVLink message into the telemetry dict."""
        self._messages_received += 1
        try:
            t = msg.get_type()
        except Exception:
            return

        with _lock:
            if t == "HEARTBEAT":
                src_sys = msg.get_srcSystem() if hasattr(msg, "get_srcSystem") else None
                src_comp = msg.get_srcComponent() if hasattr(msg, "get_srcComponent") else None
                # Ignore our own heartbeats
                if src_sys == self.source_system:
                    return
                if src_sys is not None:
                    self._target_system = src_sys
                    self._target_component = src_comp or 1
                self._telemetry["armed"] = bool(msg.base_mode & 128)
                self._telemetry_ts = time.time()

            elif t == "GLOBAL_POSITION_INT":
                self._telemetry["lat"] = msg.lat / 1e7
                self._telemetry["lng"] = msg.lon / 1e7
                self._telemetry["alt_msl"] = msg.alt / 1000.0
                self._telemetry["alt_rel"] = msg.relative_alt / 1000.0
                self._telemetry["heading_deg"] = (msg.hdg / 100.0) % 360.0
                self._telemetry["vx_mps"] = msg.vx / 100.0
                self._telemetry["vy_mps"] = msg.vy / 100.0
                self._telemetry["vz_mps"] = msg.vz / 100.0
                self._telemetry_ts = time.time()

            elif t == "ATTITUDE":
                self._telemetry["roll_rad"] = msg.roll
                self._telemetry["pitch_rad"] = msg.pitch
                self._telemetry["yaw_rad"] = msg.yaw
                self._telemetry_ts = time.time()

            elif t == "SYS_STATUS":
                self._telemetry["battery_pct"] = float(msg.battery_remaining)
                self._telemetry["voltage_mv"] = msg.voltage_battery
                self._telemetry_ts = time.time()

            elif t == "GPS_RAW_INT":
                self._telemetry["gps_fix"] = int(msg.fix_type)
                self._telemetry["gps_sats"] = int(msg.satellites_visible)
                self._telemetry_ts = time.time()

            elif t == "VFR_HUD":
                self._telemetry["groundspeed_mps"] = msg.groundspeed
                self._telemetry["climb_mps"] = msg.climb
                self._telemetry["throttle_pct"] = msg.throttle
                self._telemetry_ts = time.time()

    # ------------------------------------------------------------------
    # CommandBackend API
    # ------------------------------------------------------------------
    async def send_command(self, action: str, params: Dict[str, Any]) -> bool:
        if self._mav is None:
            return False

        try:
            from pymavlink import mavutil
        except ImportError:
            return False

        try:
            if action == "arm":
                ok = self._send_command_long(
                    mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, [1, 0, 0, 0, 0, 0, 0],
                )
            elif action == "disarm":
                ok = self._send_command_long(
                    mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, [0, 0, 0, 0, 0, 0, 0],
                )
            elif action == "takeoff":
                alt = float(params.get("altitude", 10.0))
                ok = self._send_command_long(
                    mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, [0, 0, 0, 0, 0, 0, alt],
                )
            elif action == "navigate":
                ok = self._send_set_position(
                    x_east=float(params.get("x", 0.0)),
                    y_north=float(params.get("y", 0.0)),
                    z_up=float(params.get("z", 10.0)),
                )
            elif action == "hover":
                pos = self._telemetry.get("position")
                if not pos:
                    return False
                ok = self._send_set_position(
                    x_east=pos.get("x", 0.0),
                    y_north=pos.get("y", 0.0),
                    z_up=pos.get("z", 10.0),
                )
            elif action == "land":
                ok = self._send_command_long(
                    mavutil.mavlink.MAV_CMD_NAV_LAND, [0, 0, 0, 0, 0, 0, 0],
                )
            elif action == "rtl":
                ok = self._send_command_long(
                    mavutil.mavlink.MAV_CMD_NAV_RETURN_TO_LAUNCH, [0, 0, 0, 0, 0, 0, 0],
                )
            elif action == "abort":
                # Nearest available: land in place.
                ok = self._send_command_long(
                    mavutil.mavlink.MAV_CMD_NAV_LAND, [0, 0, 0, 0, 0, 0, 0],
                )
            else:
                logger.warning("MavlinkBackend: unknown action '%s'", action)
                return False

            if ok:
                self._commands_sent += 1
            return ok

        except Exception:
            logger.exception("MavlinkBackend send_command failed for %s", action)
            return False

    def _send_command_long(self, command: int, params_7: list) -> bool:
        from pymavlink import mavutil
        target_sys = self._target_system if self._target_system is not None else 1
        target_comp = self._target_component if self._target_component is not None else 1
        p = list(params_7) + [0.0] * (7 - len(params_7))
        self._mav.mav.command_long_send(
            target_sys, target_comp, command, 0,
            p[0], p[1], p[2], p[3], p[4], p[5], p[6],
        )
        return True

    def _send_set_position(self, x_east: float, y_north: float, z_up: float) -> bool:
        # Convert ZukoIntel local NED (x=east, y=north, z=up)
        # to MAVLink NED (x=north, y=east, z=down).
        mav_x = y_north
        mav_y = x_east
        mav_z = -z_up
        target_sys = self._target_system if self._target_system is not None else 1
        target_comp = self._target_component if self._target_component is not None else 1
        self._mav.mav.set_position_target_local_ned_send(
            0,                      # time_boot_ms
            target_sys, target_comp,
            _MAV_FRAME_LOCAL_NED,
            _TYPE_MASK_POSITION_ONLY,
            mav_x, mav_y, mav_z,    # position
            0.0, 0.0, 0.0,          # velocity (ignored)
            0.0, 0.0, 0.0,          # acceleration (ignored)
            0.0, 0.0,               # yaw, yaw_rate (ignored)
        )
        return True

    async def read_telemetry(self) -> Optional[Dict[str, Any]]:
        if not self._telemetry:
            return None
        with _lock:
            return dict(self._telemetry)

    def info(self) -> Dict[str, Any]:
        return {
            "kind": "mavlink",
            "connection_string": self.connection_string,
            "source_system": self.source_system,
            "target_system": self._target_system,
            "target_component": self._target_component,
            "commands_sent": self._commands_sent,
            "messages_received": self._messages_received,
            "armed": self._telemetry.get("armed"),
        }

    # ------------------------------------------------------------------
    # Test convenience — do not call from production code
    # ------------------------------------------------------------------
    def _inject_telemetry_for_tests(self, **fields) -> None:
        """Directly seed the telemetry dict. Used only in unit tests."""
        with _lock:
            self._telemetry.update(fields)
            self._telemetry_ts = time.time()


# A single global lock guards the telemetry dict. It is module-level so
# multiple backend instances do not deadlock if instantiated together.
import threading
_lock = threading.RLock()

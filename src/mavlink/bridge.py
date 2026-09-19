"""
MAVLinkVehicleBridge — wraps a VehicleSimulator and speaks MAVLink.

Outbound:
  - HEARTBEAT          @ 1 Hz
  - SYS_STATUS         @ 1 Hz
  - BATTERY_STATUS     @ 1 Hz
  - GPS_RAW_INT        @ 1 Hz
  - GLOBAL_POSITION_INT @ 5 Hz
  - ATTITUDE           @ 10 Hz
  - VFR_HUD            @ 5 Hz

Inbound:
  - COMMAND_LONG (arm, disarm, takeoff, land, RTL)
  - SET_POSITION_TARGET_LOCAL_NED (navigate)
  - PARAM_REQUEST_LIST (returns a small stub parameter list)
"""

import asyncio
import logging
import time
from typing import Optional

from pymavlink import mavutil

from src.simulation.vehicle import VehicleSimulator
from src.mavlink.conversions import GeoOrigin

logger = logging.getLogger("mavlink.bridge")


# MAVLink constants we need
MAV_TYPE_QUADROTOR = 2
MAV_AUTOPILOT_GENERIC = 0
MAV_STATE_ACTIVE = 4
MAV_STATE_STANDBY = 3
MAV_MODE_FLAG_CUSTOM_MODE_ENABLED = 1
MAV_MODE_FLAG_SAFETY_ARMED = 128

MAV_CMD_COMPONENT_ARM_DISARM = 400
MAV_CMD_NAV_TAKEOFF = 22
MAV_CMD_NAV_LAND = 21
MAV_CMD_NAV_RETURN_TO_LAUNCH = 20

MAV_RESULT_ACCEPTED = 0
MAV_RESULT_DENIED = 2
MAV_RESULT_UNSUPPORTED = 3

FRAME_LOCAL_NED = 1

BATTERY_FUNCTION_ALL = 0
BATTERY_TYPE_LIPO = 1


class MAVLinkVehicleBridge:
    """One bridge per vehicle. Owns a UDP socket on a dedicated port."""

    # Sensor presence bitmask (simplified). Set bits we want GCS to see as healthy.
    # 3D_GYRO=1, 3D_ACCEL=2, 3D_MAG=4, ABSOLUTE_PRESSURE=8, GPS=32
    SENSORS_PRESENT = 1 | 2 | 4 | 8 | 32

    def __init__(
        self,
        vehicle: VehicleSimulator,
        udp_port: int,
        origin: GeoOrigin,
        system_id: int = 1,
        component_id: int = 1,
    ):
        self.vehicle = vehicle
        self.udp_port = udp_port
        self.origin = origin
        self.system_id = system_id
        self.component_id = component_id
        self.running = False
        self._task: Optional[asyncio.Task] = None
        self._armed = False
        self._boot_time = time.time()

        # Bind and remember-peer UDP socket
        self.mav = mavutil.mavlink_connection(
            f"udpin:127.0.0.1:{udp_port}",
            source_system=system_id,
            source_component=component_id,
        )
        logger.info("MAVLink bridge ready on udpin:127.0.0.1:%d (sysid=%d)", udp_port, system_id)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def start(self):
        if self.running:
            return
        self.running = True
        self._task = asyncio.create_task(self._run())
        logger.info("MAVLink bridge started for %s on :%d", self.vehicle.vehicle_id, self.udp_port)

    async def stop(self):
        self.running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        try:
            self.mav.close()
        except Exception:
            pass
        logger.info("MAVLink bridge stopped for %s", self.vehicle.vehicle_id)

    async def _run(self):
        try:
            await asyncio.gather(
                self._outbound_loop(),
                self._inbound_loop(),
            )
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("MAVLink bridge crashed")

    # ------------------------------------------------------------------
    # Outbound telemetry
    # ------------------------------------------------------------------
    async def _outbound_loop(self):
        # Frequencies we want: 1 Hz heartbeat, 5 Hz position/vfr, 10 Hz attitude
        hb_next = 0.0
        fast_next = 0.0
        att_next = 0.0

        while self.running:
            now = time.time()

            if now >= hb_next:
                self._send_heartbeat()
                self._send_sys_status()
                self._send_gps_raw()
                self._send_battery_status()
                hb_next = now + 1.0

            if now >= fast_next:
                self._send_global_position()
                self._send_vfr_hud()
                fast_next = now + 0.2

            if now >= att_next:
                self._send_attitude()
                att_next = now + 0.1

            await asyncio.sleep(0.02)

    def _send_heartbeat(self):
        mode_flag = MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
        if self._armed:
            mode_flag |= MAV_MODE_FLAG_SAFETY_ARMED
        state = MAV_STATE_ACTIVE if self.vehicle.status != "idle" else MAV_STATE_STANDBY
        self.mav.mav.heartbeat_send(
            MAV_TYPE_QUADROTOR,
            MAV_AUTOPILOT_GENERIC,
            mode_flag,
            0,          # custom_mode
            state,
            3,          # mavlink_version
        )

    def _send_global_position(self):
        pos = self.vehicle.position
        vel = self.vehicle.velocity
        # Simulator: x=east, y=north, z=up AGL
        # MAVLink NED: x=north, y=east, z=down
        north = pos[1]
        east = pos[0]
        up = pos[2]
        lat, lng, alt_msl = self.origin.local_to_global(north, east, up)

        # Velocities: NED, cm/s
        vn = int(vel[1] * 100)
        ve = int(vel[0] * 100)
        vd = int(-vel[2] * 100)
        # Heading: cdeg, 0-35999
        hdg = int((self.vehicle.heading % 360) * 100)

        self.mav.mav.global_position_int_send(
            int((time.time() - self._boot_time) * 1000),  # time_boot_ms
            int(lat * 1e7),
            int(lng * 1e7),
            int(alt_msl * 1000),      # mm above MSL
            int(up * 1000),           # mm above home
            vn, ve, vd,
            hdg,
        )

    def _send_gps_raw(self):
        pos = self.vehicle.position
        north = pos[1]
        east = pos[0]
        up = pos[2]
        lat, lng, alt_msl = self.origin.local_to_global(north, east, up)

        # If GPS is failed, fix_type = 0 (no fix)
        fix_type = 3 if self.vehicle.gps_ok else 0
        vel_cm_s = int((self.vehicle.velocity[0] ** 2 + self.vehicle.velocity[1] ** 2) ** 0.5 * 100)

        self.mav.mav.gps_raw_int_send(
            int((time.time() - self._boot_time) * 1e6),  # time_usec
            fix_type,
            int(lat * 1e7),
            int(lng * 1e7),
            int(alt_msl * 1000),
            100,   # eph (cm)
            150,   # epv (cm)
            vel_cm_s,
            0,     # cog
            12 if self.vehicle.gps_ok else 0,  # satellites_visible
        )

    def _send_attitude(self):
        # We don't simulate roll/pitch, so keep them zero. Yaw = heading.
        yaw = (self.vehicle.heading % 360) * 3.141592653589793 / 180.0
        self.mav.mav.attitude_send(
            int((time.time() - self._boot_time) * 1000),
            0.0, 0.0, yaw,
            0.0, 0.0, 0.0,
        )

    def _send_battery_status(self):
        pct = max(0, min(100, int(self.vehicle.battery)))
        # We'll pretend it's a 4S Li-Po: nominal 14.8V, at 100% => 16.8V, at 0% => 12.8V
        voltage_v = 12.8 + (pct / 100.0) * 4.0
        cell_voltage_mv = int(voltage_v / 4.0 * 1000)

        self.mav.mav.battery_status_send(
            0,                          # id
            BATTERY_FUNCTION_ALL,
            BATTERY_TYPE_LIPO,
            -1,                         # temperature (unknown)
            [cell_voltage_mv] * 4 + [0xFFFF] * 6,   # 10 cells, unused ones filled with 0xFFFF (65535 = not present)
            -1,                         # current_battery (unknown)
            -1,                         # current_consumed
            -1,                         # energy_consumed
            pct,
        )

    def _send_sys_status(self):
        pct = max(0, min(100, int(self.vehicle.battery)))
        voltage_v = 12.8 + (pct / 100.0) * 4.0
        self.mav.mav.sys_status_send(
            self.SENSORS_PRESENT,
            self.SENSORS_PRESENT,
            self.SENSORS_PRESENT if self.vehicle.motor_ok else 0,
            0,                          # load
            int(voltage_v * 1000),      # mV
            -1,                         # current (cA)
            pct,                        # battery remaining
            0, 0, 0, 0, 0, 0,
        )

    def _send_vfr_hud(self):
        vx, vy, vz = self.vehicle.velocity
        groundspeed = (vx * vx + vy * vy) ** 0.5
        self.mav.mav.vfr_hud_send(
            groundspeed,            # airspeed
            groundspeed,            # groundspeed
            int(self.vehicle.heading % 360),
            int(min(100, self.vehicle.battery)),   # throttle (approx)
            float(self.vehicle.position[2]),       # alt AGL
            float(vz),                             # climb
        )

    # ------------------------------------------------------------------
    # Inbound commands
    # ------------------------------------------------------------------
    async def _inbound_loop(self):
        got_any = False
        while self.running:
            try:
                msg = self.mav.recv_match(blocking=False)
            except Exception:
                logger.exception("recv_match failed")
                msg = None
            if msg:
                if not got_any:
                    logger.info(
                        "Bridge %s received first packet: %s from sysid=%s",
                        self.vehicle.vehicle_id,
                        msg.get_type(),
                        msg.get_srcSystem() if hasattr(msg, 'get_srcSystem') else '?',
                    )
                    got_any = True
                try:
                    await self._handle_message(msg)
                except Exception:
                    logger.exception("MAVLink message handling failed")
            await asyncio.sleep(0.01)

    async def _handle_message(self, msg):
        t = msg.get_type()
        if t == "BAD_DATA":
            return

        if t == "COMMAND_LONG":
            await self._handle_command_long(msg)
        elif t == "COMMAND_INT":
            await self._handle_command_long(msg)  # we treat them the same
        elif t == "SET_POSITION_TARGET_LOCAL_NED":
            await self._handle_set_position(msg)
        elif t == "PARAM_REQUEST_LIST":
            self._send_param_stub()
        elif t == "HEARTBEAT":
            # Ignore heartbeats from other systems (GCS).
            pass

    async def _handle_command_long(self, msg):
        cmd = msg.command
        # param1..7 are floats

        if cmd == MAV_CMD_COMPONENT_ARM_DISARM:
            arm = msg.param1 > 0.5
            if arm and not self.vehicle.motor_ok:
                self._ack(cmd, MAV_RESULT_DENIED)
                return
            self._armed = arm
            logger.info("Arm=%s on %s", arm, self.vehicle.vehicle_id)
            self._ack(cmd, MAV_RESULT_ACCEPTED)
            return

        if cmd == MAV_CMD_NAV_TAKEOFF:
            alt = float(msg.param7) if msg.param7 else 20.0
            result = self.vehicle.command("takeoff", {"altitude": alt})
            ok = result.get("ok", False)
            self._ack(cmd, MAV_RESULT_ACCEPTED if ok else MAV_RESULT_DENIED)
            return

        if cmd == MAV_CMD_NAV_LAND:
            result = self.vehicle.command("land", {})
            ok = result.get("ok", False)
            self._ack(cmd, MAV_RESULT_ACCEPTED if ok else MAV_RESULT_DENIED)
            return

        if cmd == MAV_CMD_NAV_RETURN_TO_LAUNCH:
            result = self.vehicle.command("rtl", {})
            ok = result.get("ok", False)
            self._ack(cmd, MAV_RESULT_ACCEPTED if ok else MAV_RESULT_DENIED)
            return

        # Unsupported command
        self._ack(cmd, MAV_RESULT_UNSUPPORTED)

    async def _handle_set_position(self, msg):
        # Only support MAV_FRAME_LOCAL_NED for now
        if msg.coordinate_frame != FRAME_LOCAL_NED:
            return

        # msg.x = north (m), msg.y = east (m), msg.z = down (m, negative = up)
        north = float(msg.x)
        east = float(msg.y)
        down = float(msg.z)

        # Convert to simulator frame: x=east, y=north, z=up (AGL)
        sim_x = east
        sim_y = north
        sim_z = -down

        logger.info(
            "SET_POSITION_TARGET → sim (%.1f, %.1f, %.1f) on %s",
            sim_x, sim_y, sim_z, self.vehicle.vehicle_id,
        )
        self.vehicle.command("navigate", {"x": sim_x, "y": sim_y, "z": max(0.0, sim_z)})

    def _send_param_stub(self):
        """Respond with a minimal set of parameters so GCS doesn't hang on initial load."""
        params = [
            ("MAV_SYS_ID", 1.0),
            ("BATT_CAPACITY", 100.0),
            ("WPNAV_SPEED", self.vehicle.max_horiz_speed * 100),   # cm/s
            ("WPNAV_ALT", 2000.0),
        ]
        for i, (name, value) in enumerate(params):
            param_id = name.encode("ascii")[:16]
            self.mav.mav.param_value_send(
                param_id,
                float(value),
                9,  # MAV_PARAM_TYPE_REAL32
                len(params),
                i,
            )

    def _ack(self, command: int, result: int):
        try:
            self.mav.mav.command_ack_send(command, result)
        except Exception:
            logger.exception("Failed to send COMMAND_ACK")

    # ------------------------------------------------------------------
    # Info
    # ------------------------------------------------------------------
    def info(self):
        return {
            "vehicle_id": self.vehicle.vehicle_id,
            "udp_port": self.udp_port,
            "connection_string": f"udpin:127.0.0.1:{self.udp_port}",
            "system_id": self.system_id,
            "component_id": self.component_id,
            "running": self.running,
            "armed": self._armed,
            "origin": {
                "lat": self.origin.lat,
                "lng": self.origin.lng,
                "alt_msl": self.origin.alt_msl,
            },
        }

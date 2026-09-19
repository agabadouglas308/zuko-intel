"""
Simulates a MAVLink GCS connecting to our vehicle.

Important: with udpin on the bridge side, the GCS must send the first packet
so the bridge learns the peer address. We send a GCS heartbeat immediately.
"""

import time
from pymavlink import mavutil

PORT = 14550
CONN = f"udpout:127.0.0.1:{PORT}"

print(f"[GCS] Opening {CONN}...")
mav = mavutil.mavlink_connection(CONN, source_system=255, source_component=0)

# Send an initial GCS heartbeat so the bridge learns our address
print("[GCS] Sending initial GCS heartbeat...")
mav.mav.heartbeat_send(
    mavutil.mavlink.MAV_TYPE_GCS,
    mavutil.mavlink.MAV_AUTOPILOT_INVALID,
    0, 0, 0, 3,
)

print("[GCS] Waiting for vehicle heartbeat...")
hb = None
deadline = time.time() + 10
while time.time() < deadline:
    # Keep sending heartbeats so the bridge maintains our address
    mav.mav.heartbeat_send(
        mavutil.mavlink.MAV_TYPE_GCS,
        mavutil.mavlink.MAV_AUTOPILOT_INVALID,
        0, 0, 0, 3,
    )
    msg = mav.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
    if msg and msg.get_srcSystem() != 255:
        hb = msg
        break

if not hb:
    print("[GCS] No vehicle heartbeat received.")
    raise SystemExit(1)

print(f"[GCS] Vehicle heartbeat: sysid={hb.get_srcSystem()} type={hb.type} autopilot={hb.autopilot} base_mode=0x{hb.base_mode:x} status={hb.system_status}")

# Read telemetry
print("[GCS] Reading telemetry for 5 seconds...")
start = time.time()
last_hb = 0
while time.time() - start < 5:
    # Send GCS heartbeat at 1 Hz to keep the address fresh
    if time.time() - last_hb > 1.0:
        mav.mav.heartbeat_send(
            mavutil.mavlink.MAV_TYPE_GCS,
            mavutil.mavlink.MAV_AUTOPILOT_INVALID,
            0, 0, 0, 3,
        )
        last_hb = time.time()

    msg = mav.recv_match(
        type=["GLOBAL_POSITION_INT", "ATTITUDE", "BATTERY_STATUS", "VFR_HUD", "GPS_RAW_INT"],
        blocking=True, timeout=0.5,
    )
    if not msg:
        continue
    t = msg.get_type()
    if t == "GLOBAL_POSITION_INT":
        print(f"  POS lat={msg.lat/1e7:.6f} lng={msg.lon/1e7:.6f} alt={msg.alt/1000:.1f}m rel={msg.relative_alt/1000:.1f}m hdg={msg.hdg/100:.0f}")
    elif t == "ATTITUDE":
        print(f"  ATT yaw={msg.yaw:.3f} rad")
    elif t == "BATTERY_STATUS":
        print(f"  BAT remaining={msg.battery_remaining}%")
    elif t == "VFR_HUD":
        print(f"  VFR gs={msg.groundspeed:.1f} m/s alt={msg.alt:.1f}m")
    elif t == "GPS_RAW_INT":
        print(f"  GPS fix={msg.fix_type} sats={msg.satellites_visible}")

# ARM
print("[GCS] Sending ARM...")
mav.mav.command_long_send(
    mav.target_system, mav.target_component,
    mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
    0, 1, 0, 0, 0, 0, 0, 0,
)
ack = mav.recv_match(type="COMMAND_ACK", blocking=True, timeout=3)
print(f"[GCS] ACK: {ack}" if ack else "[GCS] No ACK")

# TAKEOFF to 15m
print("[GCS] Sending TAKEOFF to 15m...")
mav.mav.command_long_send(
    mav.target_system, mav.target_component,
    mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
    0, 0, 0, 0, 0, 0, 0, 15.0,
)
ack = mav.recv_match(type="COMMAND_ACK", blocking=True, timeout=3)
print(f"[GCS] ACK: {ack}" if ack else "[GCS] No ACK")

# Watch climb for 8 seconds
print("[GCS] Watching climb...")
start = time.time()
last_alt = None
last_hb = time.time()
while time.time() - start < 8:
    if time.time() - last_hb > 1.0:
        mav.mav.heartbeat_send(
            mavutil.mavlink.MAV_TYPE_GCS,
            mavutil.mavlink.MAV_AUTOPILOT_INVALID,
            0, 0, 0, 3,
        )
        last_hb = time.time()

    msg = mav.recv_match(type="GLOBAL_POSITION_INT", blocking=True, timeout=0.5)
    if msg:
        alt = msg.relative_alt / 1000
        if alt != last_alt:
            print(f"  alt={alt:.2f}m")
            last_alt = alt

# LAND
print("[GCS] Sending LAND...")
mav.mav.command_long_send(
    mav.target_system, mav.target_component,
    mavutil.mavlink.MAV_CMD_NAV_LAND,
    0, 0, 0, 0, 0, 0, 0, 0,
)
ack = mav.recv_match(type="COMMAND_ACK", blocking=True, timeout=3)
print(f"[GCS] ACK: {ack}" if ack else "[GCS] No ACK")

print("[GCS] Done.")

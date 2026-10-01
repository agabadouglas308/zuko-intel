# ZukoIntel — MAVLink Integration Guide

ZukoIntel speaks MAVLink natively. The simulator wraps each vehicle in a
MAVLink bridge, so any Ground Control Station that speaks MAVLink
(QGroundControl, Mission Planner, MAVProxy) can connect to a simulated
vehicle exactly as it would to a real one.

This document explains the protocol surface, how to connect an external
GCS, and how to swap the simulator for real hardware.

---

## Why MAVLink

MAVLink is the de facto standard protocol for drone telemetry and
command. Every serious flight controller speaks it: PX4, ArduPilot,
Holybro Pixhawk, Cube, and most commercial autopilots. By building the
platform around MAVLink instead of a custom protocol, ZukoIntel can
drive:

- The Python kinematic simulator (default).
- PX4 SITL with Gazebo.
- A physical Pixhawk on a bench (hardware-in-the-loop).
- A real flying drone.

The mission logic, planner, PCS, and fail-safe are unchanged across
all four. Only the transport changes.

---

## Architecture

    Mission Control Engine (MCE)
              |
              |  HTTP REST (existing)         MAVLink (new)
              |                                   |
              v                                   v
    VehicleSimulator  <---  MAVLinkVehicleBridge
                                   |
                                   | UDP
                                   v
                        udpin:127.0.0.1:14550
                                   ^
                                   |
                         QGroundControl / Mission Planner
                         MAVProxy / any MAVLink GCS

The bridge runs inside the backend process. One bridge per vehicle,
ports assigned from 14550 upward. The REST API remains available for
programmatic control.

---

## Message Surface

### Outbound telemetry (bridge -> GCS)

| Message              | Rate  | Purpose                                    |
|----------------------|-------|--------------------------------------------|
| HEARTBEAT            | 1 Hz  | Liveness; carries armed state and mode     |
| SYS_STATUS           | 1 Hz  | Sensor presence, load, voltage, battery    |
| BATTERY_STATUS       | 1 Hz  | Cell voltages, remaining percent           |
| GPS_RAW_INT          | 1 Hz  | Lat/lng/alt, fix type, satellite count     |
| GLOBAL_POSITION_INT  | 5 Hz  | Position, velocity, heading                |
| ATTITUDE             | 10 Hz | Roll, pitch, yaw                           |
| VFR_HUD              | 5 Hz  | Airspeed, groundspeed, throttle, alt, climb|

### Inbound commands (GCS -> bridge)

| Message                        | Action                                 |
|--------------------------------|----------------------------------------|
| COMMAND_LONG (ARM/DISARM)      | Sets armed state                       |
| COMMAND_LONG (NAV_TAKEOFF)     | Vehicle takes off to specified altitude|
| COMMAND_LONG (NAV_LAND)        | Vehicle lands                          |
| COMMAND_LONG (NAV_RETURN_TO_LAUNCH) | Vehicle returns to origin        |
| SET_POSITION_TARGET_LOCAL_NED  | Fly to (north, east, down) target      |
| PARAM_REQUEST_LIST             | Returns a small stub parameter list    |

Every command receives a COMMAND_ACK with the standard result code
(0 = accepted, 2 = denied, 3 = unsupported).

---

## Connecting QGroundControl

1. Install QGroundControl: https://qgroundcontrol.com/
2. Start the ZukoIntel backend and create a vehicle via the dashboard
   or via the API:

       curl -X POST http://localhost:8001/sim/vehicles \
         -H "Authorization: Bearer $TOKEN" \
         -H "Content-Type: application/json" \
         -d '{"name": "qgc-test"}'

   The response includes a "mavlink" block with udp_port (usually 14550).

3. In QGroundControl:
   - Go to Application Settings -> Comm Links.
   - Add a new link:
     - Name: ZukoIntel Sim
     - Type: UDP
     - Port: 14550
     - Server: unchecked
   - Click Connect.

4. QGroundControl should discover the vehicle within a few seconds.
   You will see:
   - Vehicle icon on the map at the origin (default London).
   - Battery ~100%.
   - GPS fix 3 with 12 satellites.
   - Vehicle status "Standby" (idle).

5. Use QGC to ARM and TAKEOFF. The simulated vehicle will climb and
   stream telemetry back to QGC in real time.

---

## Connecting Mission Planner

1. Download Mission Planner: https://ardupilot.org/planner/
2. Start the backend and create a vehicle (see above).
3. In Mission Planner:
   - Top-right dropdown: select UDP.
   - Click Connect.
   - Set the port to 14550.
4. Mission Planner will discover the vehicle.

---

## Connecting MAVProxy (CLI)

    pip install MAVProxy
    mavproxy.py --master=udpout:127.0.0.1:14550 \
                --out=udpout:127.0.0.1:14551

Inside MAVProxy:

    module load console
    arm throttle
    takeoff 20
    module load map

You can also send MAVLink commands from a Python script:

    from pymavlink import mavutil

    mav = mavutil.mavlink_connection("udpout:127.0.0.1:14550",
                                     source_system=255)
    mav.wait_heartbeat(timeout=10)

    # Arm
    mav.mav.command_long_send(
        mav.target_system, mav.target_component,
        mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
        0, 1, 0, 0, 0, 0, 0, 0,
    )

    # Take off to 15 m
    mav.mav.command_long_send(
        mav.target_system, mav.target_component,
        mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
        0, 0, 0, 0, 0, 0, 0, 15.0,
    )

---

## Test Script

A ready-to-run GCS simulator lives in test_mavlink.py. It connects to
udpin:127.0.0.1:14550, waits for a heartbeat, prints telemetry, sends
ARM + TAKEOFF + LAND, and prints the COMMAND_ACK for each.

    cd ~/zuko_intel
    source venv312/bin/activate
    python3 test_mavlink.py

Expected output:

    [GCS] Opening udpout:127.0.0.1:14550...
    [GCS] Sending initial GCS heartbeat...
    [GCS] Vehicle heartbeat: sysid=1 type=2 autopilot=0
    [GCS] Reading telemetry for 5 seconds...
      GPS fix=3 sats=12
      BAT remaining=100%
      POS lat=51.507400 lng=-0.127800 alt=0.3m
    [GCS] Sending ARM...
    [GCS] ACK: COMMAND_ACK {command : 400, result : 0}
    [GCS] Sending TAKEOFF to 15m...
    [GCS] ACK: COMMAND_ACK {command : 22, result : 0}
    [GCS] Watching climb...
      alt=0.61m
      alt=1.21m
      ...
      alt=14.54m
    [GCS] Sending LAND...
    [GCS] ACK: COMMAND_ACK {command : 21, result : 0}

---

## Coordinate Frames

The simulator uses a local frame:

- x = east (meters)
- y = north (meters)
- z = up (meters, AGL)

MAVLink uses NED:

- x = north
- y = east
- z = down

The bridge converts between them. Geographic conversion uses the
configured origin (default: London, 51.5074, -0.1278). Change the
origin at runtime via POST /sim/origin.

---

## Port Allocation

- 14550 — first vehicle
- 14551 — second vehicle
- 14552 — third vehicle
- ...

Each vehicle's port is shown in its creation response under
"mavlink.udp_port" and via GET /sim/vehicles/{id}/mavlink.

---

## Swapping in Real Hardware

The bridge wraps a VehicleSimulator. To make ZukoIntel drive real
hardware:

1. Replace the simulator with a passthrough wrapper that forwards
   commands to the real device.
2. Point the bridge at the device's MAVLink endpoint instead of a
   loopback UDP port.
3. Update the origin to the actual launch site coordinates.

The MCE, HTN planner, PCS, fail-safe, and dashboard remain unchanged.
The architecture is designed so hardware is a transport detail, not a
platform rewrite.

For PX4 SITL, the sequence is:

1. Start PX4 SITL with Gazebo.
2. PX4 exposes MAVLink on udp:14540 (default).
3. Point the bridge at udpout:127.0.0.1:14540.
4. The MCE drives PX4 exactly as it drives the simulator.

---

## Security Notes

- MAVLink has no authentication. On a shared network, run MAVLink
  inside a VPN or over an encrypted tunnel.
- The current bridge binds to loopback (127.0.0.1) only. To accept
  external GCS connections, change the binding in
  src/mavlink/bridge.py from udpin:127.0.0.1 to udpin:0.0.0.0 and
  secure the network accordingly.
- Never expose a live MAVLink port to the public internet.

---

## Troubleshooting

| Symptom                          | Likely cause                                |
|----------------------------------|---------------------------------------------|
| No heartbeat in QGC              | Wrong port, or GCS not sending its own HB   |
| Wrong location on the map        | Origin not set to your area                 |
| ARM denied (result 2)            | motor_ok flag is false (failure injected)   |
| Takeoff climbs then stops        | Battery below fail-safe threshold           |
| Bridge not bound to UDP port     | Backend not restarted after vehicle created |
| ECONNRESET on the frontend       | Backend crashed; check terminal for traceback |

Verify the socket is bound:

    sudo ss -ulnp | grep 14550

Expected output:

    UNCONN 0 0 127.0.0.1:14550 0.0.0.0:* users:(("python3",pid=...,fd=...))

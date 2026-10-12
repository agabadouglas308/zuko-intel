"""
Phase 11.5 — MavlinkBackend ↔ MAVLinkVehicleBridge loopback.

Proves the entire MAVLink command and telemetry path works end to end
over real UDP, no PX4 needed. Same wire protocol that will drive the
Pixhawk 6C.

Uses a distinct UDP port (15500+) to avoid clashing with the backend's
live bridges (14550+).
"""
import asyncio

import pytest

from src.agent_runtime.backends.mavlink_backend import MavlinkBackend
from src.mavlink.bridge import MAVLinkVehicleBridge
from src.mavlink.conversions import GeoOrigin
from src.simulation.vehicle import VehicleSimulator


LOOPBACK_PORT = 15500


async def _wait_for(predicate, timeout_s: float = 5.0, poll_s: float = 0.1):
    deadline = asyncio.get_running_loop().time() + timeout_s
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(poll_s)
    return False


async def _tick_vehicle(vehicle, stop_event: asyncio.Event, interval: float = 0.05):
    """
    Background tick loop for the simulator. The real backend runs this
    inside simulation_manager.start_loop(); a test that uses a
    standalone VehicleSimulator must supply its own.
    """
    while not stop_event.is_set():
        vehicle.tick(interval)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            pass


@pytest.mark.asyncio
async def test_loopback_takeoff_and_telemetry():
    """
    Spin up a simulator, wrap it in the MAVLink bridge, connect
    MavlinkBackend to the bridge, arm, take off, and observe altitude
    climb through the wire.
    """
    vehicle = VehicleSimulator("mav-loopback")
    origin = GeoOrigin(51.5074, -0.1278, 0.0)
    bridge = MAVLinkVehicleBridge(
        vehicle=vehicle,
        udp_port=LOOPBACK_PORT,
        origin=origin,
        system_id=1,
        component_id=1,
    )
    await bridge.start()

    backend = MavlinkBackend(
        connection_string=f"udpout:127.0.0.1:{LOOPBACK_PORT}",
        source_system=255,
        source_component=0,
    )
    await backend.open()

    tick_stop = asyncio.Event()
    tick_task = asyncio.create_task(_tick_vehicle(vehicle, tick_stop))

    try:
        # Wait for the backend to see at least one heartbeat
        ok = await _wait_for(
            lambda: backend._target_system is not None,
            timeout_s=5.0,
        )
        assert ok, "backend did not learn target system from heartbeat"

        # Arm
        ok = await backend.send_command("arm", {})
        assert ok is True

        # Take off to 15 m
        ok = await backend.send_command("takeoff", {"altitude": 15.0})
        assert ok is True

        # Wait for the vehicle to climb
        def climbed():
            return vehicle.position[2] > 2.0

        ok = await _wait_for(climbed, timeout_s=8.0)
        assert ok, f"vehicle did not climb; pos={vehicle.position}"

        # Backend should see altitude via telemetry
        t = await backend.read_telemetry()
        assert t is not None
        assert "alt_rel" in t
        assert t["alt_rel"] > 0.5, f"telemetry alt_rel too low: {t}"

    finally:
        tick_stop.set()
        tick_task.cancel()
        try:
            await tick_task
        except (asyncio.CancelledError, Exception):
            pass
        await backend.close()
        await bridge.stop()


@pytest.mark.asyncio
async def test_loopback_navigate():
    """
    Send a navigate command over MAVLink; verify the simulator's
    target is updated.
    """
    vehicle = VehicleSimulator("mav-loopback-nav")
    origin = GeoOrigin(51.5074, -0.1278, 0.0)
    bridge = MAVLinkVehicleBridge(
        vehicle=vehicle,
        udp_port=LOOPBACK_PORT + 1,
        origin=origin,
        system_id=2,
        component_id=1,
    )
    await bridge.start()

    backend = MavlinkBackend(
        connection_string=f"udpout:127.0.0.1:{LOOPBACK_PORT + 1}",
        source_system=254,
        source_component=0,
    )
    await backend.open()

    try:
        ok = await _wait_for(
            lambda: backend._target_system is not None,
            timeout_s=5.0,
        )
        assert ok

        # Navigate to sim (x=50, y=30, z=20) — the backend converts to
        # MAVLink NED (x=north=30, y=east=50, z=down=-20).
        ok = await backend.send_command(
            "navigate", {"x": 50.0, "y": 30.0, "z": 20.0},
        )
        assert ok is True

        # Wait for the simulator to accept and set a target
        def has_target():
            return vehicle.target is not None

        ok = await _wait_for(has_target, timeout_s=3.0)
        assert ok, "simulator did not receive navigate target"

        # The simulator's frame matches ZukoIntel's (x=east, y=north)
        tx, ty, tz = vehicle.target
        assert abs(tx - 50.0) < 1.0, f"x mismatch: {tx}"
        assert abs(ty - 30.0) < 1.0, f"y mismatch: {ty}"
        assert abs(tz - 20.0) < 1.0, f"z mismatch: {tz}"

    finally:
        await backend.close()
        await bridge.stop()

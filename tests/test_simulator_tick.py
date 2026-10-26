"""Simulator tick regression: a dt spike must not freeze the vehicle."""


def test_simulator_recovers_from_stalled_tick():
    from src.simulation.vehicle import VehicleSimulator

    v = VehicleSimulator("stall-test", home=(0.0, 0.0, 0.0))
    v.command("takeoff", {"altitude": 10.0})
    v.tick(30.0)  # event loop stalled; tick must clamp, not drop
    assert v.position[2] > 0
    v.tick(0.1)
    assert v.position[2] > 0
    assert v.last_tick > 0

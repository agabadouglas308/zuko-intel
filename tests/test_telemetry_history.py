"""Phase 10.4 — vehicle telemetry history."""
import time

from src.simulation.vehicle import VehicleSimulator


def test_history_starts_empty():
    v = VehicleSimulator("th-1")
    assert len(v.telemetry_history) == 0


def test_history_fills_on_tick():
    v = VehicleSimulator("th-2")
    v.command("navigate", {"x": 50, "y": 30, "z": 20})
    for _ in range(20):
        v.tick(0.1)
    # At 0.5s cadence over 2s of ticks, expect 3-5 snapshots
    assert 2 <= len(v.telemetry_history) <= 6


def test_history_has_required_fields():
    v = VehicleSimulator("th-3")
    v.tick(0.6)   # force at least one snapshot
    assert len(v.telemetry_history) >= 1
    s = v.telemetry_history[0]
    for k in ("ts", "position", "velocity", "heading", "battery", "status", "gps_ok", "motor_ok"):
        assert k in s
    assert set(s["position"].keys()) == {"x", "y", "z"}


def test_history_since_returns_after_ts():
    v = VehicleSimulator("th-4")
    v.tick(0.6)
    v.tick(0.6)
    time.sleep(0.05)
    cutoff = time.time()
    v.tick(0.6)
    v.tick(0.6)
    recent = v.telemetry_history_since(cutoff)
    assert len(recent) >= 1
    for s in recent:
        assert s["ts"] > cutoff


def test_history_since_empty_when_future():
    v = VehicleSimulator("th-5")
    v.tick(0.6)
    assert v.telemetry_history_since(time.time() + 1000) == []


def test_history_bounded():
    v = VehicleSimulator("th-6")
    # Inject directly to prove capacity enforcement
    for i in range(4000):
        v.telemetry_history.append({"ts": float(i), "position": {"x": 0, "y": 0, "z": 0}})
    assert len(v.telemetry_history) == 3000
    # Oldest dropped
    first_ts = v.telemetry_history[0]["ts"]
    assert first_ts >= 1000.0

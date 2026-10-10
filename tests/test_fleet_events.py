"""
Phase 8 follow-on — fleet event buffer tests.
"""
import time
import pytest

from src.fleet import FleetEventBuffer, FleetEvent, fleet_event_buffer


def test_append_and_list():
    buf = FleetEventBuffer()
    buf.append(
        fleet_id="f1", kind="promote_leader",
        vehicle_id="v1", reason="leader lost",
    )
    buf.append(
        fleet_id="f1", kind="relay_position",
        vehicle_id="v2", reason="relay",
    )
    items = buf.list("f1")
    assert len(items) == 2
    # Newest first
    assert items[0].kind == "relay_position"
    assert items[1].kind == "promote_leader"


def test_list_is_per_fleet():
    buf = FleetEventBuffer()
    buf.append("f1", "promote_leader", "v1", "a")
    buf.append("f2", "hold_position", "v2", "b")
    assert len(buf.list("f1")) == 1
    assert len(buf.list("f2")) == 1
    assert len(buf.list("f3")) == 0


def test_since_filter():
    buf = FleetEventBuffer()
    e1 = buf.append("f1", "promote_leader", "v1", "a")
    time.sleep(0.05)
    e2 = buf.append("f1", "relay_position", "v2", "b")
    # Only e2 is newer than e1.ts
    items = buf.list("f1", since_ts=e1.ts)
    ids = {e.id for e in items}
    assert e2.id in ids
    assert e1.id not in ids


def test_capacity_enforced():
    buf = FleetEventBuffer(capacity=5)
    for i in range(10):
        buf.append("f1", "promote_leader", f"v{i}", f"r{i}")
    items = buf.list("f1", limit=100)
    assert len(items) == 5
    # The most recent five survive
    assert items[0].vehicle_id == "v9"


def test_clear_one_fleet():
    buf = FleetEventBuffer()
    buf.append("f1", "promote_leader", "v1", "a")
    buf.append("f2", "hold_position", "v2", "b")
    buf.clear("f1")
    assert len(buf.list("f1")) == 0
    assert len(buf.list("f2")) == 1


def test_clear_all():
    buf = FleetEventBuffer()
    buf.append("f1", "promote_leader", "v1", "a")
    buf.append("f2", "hold_position", "v2", "b")
    buf.clear()
    assert len(buf.list("f1")) == 0
    assert len(buf.list("f2")) == 0


def test_event_to_dict_shape():
    e = FleetEvent(
        id="x", fleet_id="f1", ts=1.0, kind="promote_leader",
        vehicle_id="v1", reason="r",
        details={"k": "v"}, actor="swarm_policy",
    )
    d = e.to_dict()
    for k in ("id", "fleet_id", "ts", "kind", "vehicle_id", "reason", "details", "actor"):
        assert k in d


def test_global_buffer_importable():
    from src.fleet import fleet_event_buffer as feb
    assert feb is not None
    assert hasattr(feb, "append")
    assert hasattr(feb, "list")


def test_default_actor():
    buf = FleetEventBuffer()
    ev = buf.append("f1", "promote_leader", "v1", "a")
    assert ev.actor == "swarm_policy"


def test_custom_actor():
    buf = FleetEventBuffer()
    ev = buf.append("f1", "hold_position", "v1", "a", actor="demo")
    assert ev.actor == "demo"

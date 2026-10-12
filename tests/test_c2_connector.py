"""Phase 11.1 — C2Connector abstraction."""
import asyncio
import json
import os
import tempfile

import pytest

from src.c2 import (
    C2Event,
    C2Dispatcher,
    NullConnector,
    FileConnector,
    HttpConnector,
    severity_for,
    SEVERITY_INFO,
    SEVERITY_WARNING,
    SEVERITY_CRITICAL,
)


# ---------------------------------------------------------------------------
# Severity mapping
# ---------------------------------------------------------------------------

def test_severity_default_info():
    assert severity_for("plan_validated") == SEVERITY_INFO
    assert severity_for("task_start") == SEVERITY_INFO


def test_severity_warning_events():
    assert severity_for("constraint_violation") == SEVERITY_WARNING
    assert severity_for("effector_fired") == SEVERITY_WARNING


def test_severity_critical_events():
    assert severity_for("mission_failed") == SEVERITY_CRITICAL
    assert severity_for("failsafe_triggered") == SEVERITY_CRITICAL
    assert severity_for("kinetic_intercept") == SEVERITY_CRITICAL


# ---------------------------------------------------------------------------
# C2Event
# ---------------------------------------------------------------------------

def test_event_from_mission_event():
    ev = C2Event.from_mission_event(
        mission_id="m-1",
        event_type="mission_failed",
        actor="system",
        details={"reason": "battery"},
    )
    assert ev.mission_id == "m-1"
    assert ev.event_type == "mission_failed"
    assert ev.severity == SEVERITY_CRITICAL
    assert "battery" in ev.payload["reason"]


def test_event_extracts_vehicle_ids():
    ev = C2Event.from_mission_event(
        mission_id="m-1", event_type="fleet_allocated", actor="system",
        details={"vehicle_ids": ["v1", "v2"]},
    )
    assert ev.vehicle_ids == ["v1", "v2"]


def test_event_deduplicates_vehicle_ids():
    ev = C2Event.from_mission_event(
        mission_id="m-1", event_type="x", actor="system",
        details={"vehicle_ids": ["v1", "v1", "v2"]},
    )
    assert ev.vehicle_ids == ["v1", "v2"]


def test_event_handles_single_vehicle_id():
    ev = C2Event.from_mission_event(
        mission_id="m-1", event_type="x", actor="system",
        details={"vehicle_id": "v1"},
    )
    assert ev.vehicle_ids == ["v1"]


# ---------------------------------------------------------------------------
# NullConnector
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_null_connector_accepts():
    c = NullConnector()
    ok = await c.push([C2Event()])
    assert ok is True


# ---------------------------------------------------------------------------
# FileConnector
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_file_connector_writes_jsonl():
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "c2.jsonl")
        c = FileConnector(path=path)
        await c.push([
            C2Event(mission_id="m-1", event_type="a"),
            C2Event(mission_id="m-2", event_type="b"),
        ])
        with open(path) as f:
            lines = f.readlines()
        assert len(lines) == 2
        assert json.loads(lines[0])["mission_id"] == "m-1"
        assert json.loads(lines[1])["mission_id"] == "m-2"


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------

class _RecordingConnector(NullConnector):
    name = "recording"
    def __init__(self):
        self.batches = []
    async def push(self, events):
        self.batches.append(list(events))
        return True


class _FailingConnector(NullConnector):
    name = "failing"
    def __init__(self):
        self.calls = 0
    async def push(self, events):
        self.calls += 1
        return False


@pytest.mark.asyncio
async def test_dispatcher_forwards_to_connector():
    d = C2Dispatcher()
    rec = _RecordingConnector()
    d.set_connector(rec)
    await d.dispatch(C2Event(mission_id="m-1"))
    assert len(rec.batches) == 1
    assert rec.batches[0][0].mission_id == "m-1"


@pytest.mark.asyncio
async def test_dispatcher_buffers_on_failure():
    d = C2Dispatcher()
    fail = _FailingConnector()
    d.set_connector(fail)
    await d.dispatch(C2Event(mission_id="m-1"))
    assert d.pending == 1
    await d.dispatch(C2Event(mission_id="m-2"))
    assert d.pending == 2


@pytest.mark.asyncio
async def test_dispatcher_flush_drains_when_recovery():
    d = C2Dispatcher()
    fail = _FailingConnector()
    d.set_connector(fail)
    await d.dispatch(C2Event(mission_id="m-1"))
    assert d.pending == 1
    # Swap in a healthy connector; flush should deliver
    rec = _RecordingConnector()
    d.set_connector(rec)
    delivered = await d.flush()
    assert delivered == 1
    assert d.pending == 0
    assert rec.batches[0][0].mission_id == "m-1"


@pytest.mark.asyncio
async def test_dispatcher_no_connectors_is_silent():
    d = C2Dispatcher()
    await d.dispatch(C2Event(mission_id="m-1"))  # no connectors
    assert d.pending == 0


@pytest.mark.asyncio
async def test_dispatcher_buffer_bounded():
    d = C2Dispatcher(capacity=3)
    fail = _FailingConnector()
    d.set_connector(fail)
    for i in range(10):
        await d.dispatch(C2Event(mission_id=f"m-{i}"))
    assert d.pending == 3
    # The three most recent survive
    assert [e.mission_id for e in d._buffer] == ["m-7", "m-8", "m-9"]


def test_dispatcher_stats_shape():
    d = C2Dispatcher()
    d.set_connector(NullConnector())
    s = d.stats()
    assert "connectors" in s
    assert "pending" in s
    assert "capacity" in s


# ---------------------------------------------------------------------------
# HttpConnector — construction only
# ---------------------------------------------------------------------------

def test_http_connector_requires_url():
    with pytest.raises(ValueError):
        HttpConnector(url="")


def test_http_connector_info():
    c = HttpConnector(url="https://example.test/c2")
    info = c.info()
    assert info["name"] == "http"
    assert info["url"] == "https://example.test/c2"

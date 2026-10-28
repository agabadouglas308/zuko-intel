"""MCE comms-loss handling.

The original code called `_check_comms_loss` without implementing it, so a
single missed telemetry poll crashed the mission with AttributeError.
"""
import time
from types import SimpleNamespace

import pytest

from backend.services.mce_service import MCEService
from src.fleet import CommsLossPolicy, Fleet, FleetMember, fleet_registry

pytestmark = pytest.mark.asyncio


def _mission(mid="m-comms"):
    return SimpleNamespace(id=mid, state=None)


async def test_first_miss_starts_grace_clock(monkeypatch):
    svc = MCEService(api_base="http://127.0.0.1:1")
    logged = []
    monkeypatch.setattr(svc, "_log_event", lambda *a, **k: logged.append(a))

    await svc._check_comms_loss(None, _mission(), "v1", "tok")
    assert "v1" in svc._last_comms["m-comms"]
    assert logged == []


async def test_single_miss_does_not_abort(monkeypatch):
    svc = MCEService(api_base="http://127.0.0.1:1")
    monkeypatch.setattr(svc, "_log_event", lambda *a, **k: None)
    # First miss anchors, second occurs immediately: still inside grace.
    await svc._check_comms_loss(None, _mission(), "v1", "tok")
    await svc._check_comms_loss(None, _mission(), "v1", "tok")


async def test_continue_policy_logs_once_and_keeps_waiting(monkeypatch):
    svc = MCEService(api_base="http://127.0.0.1:1")
    events = []
    monkeypatch.setattr(svc, "_log_event", lambda *a, **k: events.append(a))
    svc._last_comms["m-comms"] = {"v1": time.time() - 100}

    await svc._check_comms_loss(None, _mission(), "v1", "tok")
    await svc._check_comms_loss(None, _mission(), "v1", "tok")
    assert len([e for e in events if e[2] == "comms_lost"]) == 1


async def test_fleet_rtl_policy_aborts_with_clear_reason(monkeypatch):
    fleet = Fleet(
        name="comms-test",
        members=[FleetMember(vehicle_id="v-rtl")],
        comms_loss_policy=CommsLossPolicy(timeout_s=5.0, action="rtl"),
    )
    fleet_registry.register(fleet)
    sent = []

    async def fake_send(vid, cmd, params, token):
        sent.append((vid, cmd))
        return True

    try:
        svc = MCEService(api_base="http://127.0.0.1:1")
        monkeypatch.setattr(svc, "_log_event", lambda *a, **k: None)
        monkeypatch.setattr(svc, "_send_vehicle_command", fake_send)
        svc._last_comms["m-comms"] = {"v-rtl": time.time() - 60}

        with pytest.raises(RuntimeError) as exc:
            await svc._check_comms_loss(None, _mission(), "v-rtl", "tok")
        assert "Comms lost" in str(exc.value)
        assert sent == [("v-rtl", "rtl")]
    finally:
        fleet_registry.unregister(fleet.id)

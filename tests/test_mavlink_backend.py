"""Phase 11.5 — MavlinkBackend unit tests (no wire required)."""
import asyncio
import pytest

from src.agent_runtime.backends.mavlink_backend import MavlinkBackend
from src.agent_runtime.command_backend import CommandBackend, CommandBackendError


def test_mavlink_backend_implements_command_backend():
    b = MavlinkBackend("udpout:127.0.0.1:15500")
    assert isinstance(b, CommandBackend)


def test_mavlink_backend_info_shape():
    b = MavlinkBackend("udpout:127.0.0.1:15500", source_system=255)
    info = b.info()
    assert info["kind"] == "mavlink"
    assert info["connection_string"] == "udpout:127.0.0.1:15500"
    assert info["source_system"] == 255
    assert info["commands_sent"] == 0
    assert info["messages_received"] == 0


@pytest.mark.asyncio
async def test_send_command_fails_when_not_open():
    b = MavlinkBackend("udpout:127.0.0.1:15500")
    # Never opened — _mav is None
    ok = await b.send_command("takeoff", {"altitude": 10.0})
    assert ok is False


@pytest.mark.asyncio
async def test_read_telemetry_returns_none_when_empty():
    b = MavlinkBackend("udpout:127.0.0.1:15500")
    t = await b.read_telemetry()
    assert t is None


@pytest.mark.asyncio
async def test_read_telemetry_returns_seeded_dict():
    b = MavlinkBackend("udpout:127.0.0.1:15500")
    b._inject_telemetry_for_tests(armed=True, alt_rel=15.0)
    t = await b.read_telemetry()
    assert t["armed"] is True
    assert t["alt_rel"] == 15.0


@pytest.mark.asyncio
async def test_open_without_pymavlink_raises_cleanly(monkeypatch):
    """If pymavlink is missing, open() raises CommandBackendError, not ImportError."""
    import builtins
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pymavlink":
            raise ImportError("simulated missing pymavlink")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    b = MavlinkBackend("udpout:127.0.0.1:15500")
    with pytest.raises(CommandBackendError):
        await b.open()


def test_unknown_action_logged_and_returns_false_when_closed():
    b = MavlinkBackend("udpout:127.0.0.1:15500")

    async def check():
        return await b.send_command("frobnicate", {})
    assert asyncio.run(check()) is False

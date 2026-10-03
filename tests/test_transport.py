"""
Tests for the Flight Agent transport abstraction.
"""
import asyncio
import pytest

from src.agent_runtime.transports import (
    make_transport,
    list_transports,
    UdpTransport,
    SerialTransport,
    CanTransport,
    TransportError,
    TransportNotImplementedError,
)


@pytest.mark.asyncio
async def test_udp_transport_lifecycle():
    t = make_transport("udp", remote_host="127.0.0.1", remote_port=15000)
    assert isinstance(t, UdpTransport)
    assert t.is_connected() is False

    await t.open()
    assert t.is_connected() is True

    info = t.info()
    assert info["kind"] == "udp"
    assert info["connected"] is True
    assert info["remote_port"] == 15000

    await t.close()
    assert t.is_connected() is False


@pytest.mark.asyncio
async def test_udp_transport_loopback():
    """Send to self on a private port, read back."""
    port = 15001
    t = make_transport("udp", local_port=port, remote_host="127.0.0.1", remote_port=port)
    await t.open()
    try:
        await t.send(b"hello-zukointel")
        # Give the event loop a moment to deliver
        for _ in range(20):
            data = await t.receive(timeout=0.05)
            if data:
                break
        assert data == b"hello-zukointel"
    finally:
        await t.close()


@pytest.mark.asyncio
async def test_serial_transport_is_stub():
    t = make_transport("serial", device="/dev/ttyFAKE0")
    assert isinstance(t, SerialTransport)
    with pytest.raises(TransportNotImplementedError):
        await t.open()
    assert t.is_connected() is False
    info = t.info()
    assert info["status"] == "stub"


@pytest.mark.asyncio
async def test_can_transport_is_stub():
    t = make_transport("can", interface="can0")
    assert isinstance(t, CanTransport)
    with pytest.raises(TransportNotImplementedError):
        await t.open()
    info = t.info()
    assert info["status"] == "stub"
    assert "CAN" in info["note"]


def test_make_transport_unknown_kind():
    with pytest.raises(TransportError):
        make_transport("magic_link")


def test_list_transports_reports_all_kinds():
    status = list_transports()
    assert "udp" in status
    assert "serial" in status
    assert "can" in status
    # Stubs report "stub"; UDP reports its default (not "stub")
    assert status["serial"] == "stub"
    assert status["can"] == "stub"

"""
Tests for the AirLink envelope: framing, HMAC, and replay protection.
"""
import pytest

from src.agent_runtime.airlink import (
    AirLinkEnvelope,
    AirLinkAuthError,
    AirLinkReplayError,
    AirLinkFormatError,
    FrameType,
    MAGIC,
    VERSION,
)
from src.agent_runtime.airlink.envelope import generate_key, derive_key


def test_generate_and_derive_keys():
    k = generate_key()
    assert len(k) == 32
    d = derive_key("hello")
    assert len(d) == 32
    # Deterministic derivation
    assert derive_key("hello") == d


def test_wrap_unwrap_roundtrip():
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    payload = b'{"hello": "world"}'
    packet = tx.wrap(FrameType.TELEMETRY, payload)

    frame_type, received, seq = rx.unwrap(packet)
    assert frame_type == FrameType.TELEMETRY
    assert received == payload
    assert seq == 0


def test_unwrap_rejects_wrong_key():
    tx = AirLinkEnvelope(generate_key())
    rx = AirLinkEnvelope(generate_key())   # different key

    packet = tx.wrap(FrameType.COMMAND, b"secret")
    with pytest.raises(AirLinkAuthError):
        rx.unwrap(packet)


def test_unwrap_rejects_tampered_payload():
    from src.agent_runtime.airlink.envelope import HEADER_SIZE
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    payload = b"1234567890"
    packet = bytearray(tx.wrap(FrameType.COMMAND, payload))
    # Flip one bit in the payload (right after the header)
    packet[HEADER_SIZE] ^= 0x01

    with pytest.raises(AirLinkAuthError):
        rx.unwrap(bytes(packet))


def test_unwrap_rejects_tampered_header():
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    packet = bytearray(tx.wrap(FrameType.COMMAND, b"payload"))
    # Flip a byte in the magic (header)
    packet[0] ^= 0xFF

    with pytest.raises(AirLinkAuthError):
        rx.unwrap(bytes(packet))


def test_unwrap_rejects_truncated_packet():
    key = generate_key()
    rx = AirLinkEnvelope(key)
    with pytest.raises(AirLinkFormatError):
        rx.unwrap(b"too-short")


def test_unwrap_rejects_bad_magic():
    """
    Craft a packet that passes HMAC but has bad magic.
    Since HMAC covers the whole header, a bad-magic packet can only be
    constructed by the key holder. This tests that formatting errors are
    caught after authentication.
    """
    import struct, hmac, hashlib
    key = generate_key()
    header = struct.pack(
        ">2sBBBQQI",
        b"\x00\x00",   # wrong magic
        VERSION, 1, 0, 0, 0, 0,
    )
    body = header
    sig = hmac.new(key, body, hashlib.sha256).digest()
    packet = body + sig

    rx = AirLinkEnvelope(key)
    with pytest.raises(AirLinkFormatError):
        rx.unwrap(packet)


def test_replay_rejected():
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    packet = tx.wrap(FrameType.COMMAND, b"move")
    rx.unwrap(packet)   # first time OK

    with pytest.raises(AirLinkReplayError):
        rx.unwrap(packet)   # replay


def test_sequence_gap_accepted():
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    p1 = tx.wrap(FrameType.COMMAND, b"one")
    tx.wrap(FrameType.COMMAND, b"lost")   # dropped in transit
    p3 = tx.wrap(FrameType.COMMAND, b"three")

    rx.unwrap(p1)
    rx.unwrap(p3)   # gap is fine, newer seq


def test_out_of_window_rejected():
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    packets = [tx.wrap(FrameType.COMMAND, f"m{i}".encode()) for i in range(200)]

    # Receive the first one (seq 0)
    rx.unwrap(packets[0])

    # Advance past the window
    for p in packets[1:150]:
        rx.unwrap(p)

    # Old packet is now outside the receive window
    with pytest.raises(AirLinkReplayError):
        rx.unwrap(packets[0])


def test_stats_reflect_activity():
    key = generate_key()
    tx = AirLinkEnvelope(key)
    rx = AirLinkEnvelope(key)

    tx.wrap(FrameType.HEARTBEAT, b"")
    tx.wrap(FrameType.HEARTBEAT, b"")

    p = tx.wrap(FrameType.TELEMETRY, b"x")   # seq == 2
    rx.unwrap(p)

    tx_stats = tx.stats()
    rx_stats = rx.stats()

    # Sender has issued three frames (seq 0, 1, 2)
    assert tx_stats["send_seq"] == 3
    # Receiver saw the third frame (seq 2)
    assert rx_stats["recv_highest"] == 2

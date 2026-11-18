"""
Tests for AirLink v2 (encrypted envelope).

Covers the v2 codec added in Commit 1:
    - roundtrip
    - wrong key rejected
    - tampered ciphertext rejected
    - tampered header rejected (AAD)
    - truncated packet rejected
    - replay rejected
    - sequence gap accepted
    - out-of-window rejected
    - empty payload (heartbeat)
    - directional key requirement
    - cannot wrap without session keys
    - overhead comparison to v1
    - unknown version rejected
    - v1 still works after v2 defined (regression)
"""
import pytest

from src.agent_runtime.airlink import (
    AirLinkEnvelope,
    AirLinkError,
    AirLinkAuthError,
    AirLinkFormatError,
    AirLinkReplayError,
    FrameType,
)
from src.agent_runtime.airlink.envelope import (
    VERSION_V1,
    VERSION_V2,
    HEADER_SIZE,
    HMAC_SIZE,
    GCM_TAG_SIZE,
    generate_key,
)


def _paired_v2_envelopes():
    """Create two envelopes with the same directional keys."""
    k_g2d = generate_key()
    k_d2g = generate_key()
    tx = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    rx = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    tx.install_session_keys(tx_key=k_g2d, rx_key=k_d2g)
    rx.install_session_keys(tx_key=k_d2g, rx_key=k_g2d)
    return tx, rx


# ---------------------------------------------------------------------------
# Data plane
# ---------------------------------------------------------------------------

def test_v2_roundtrip():
    tx, rx = _paired_v2_envelopes()
    payload = b'{"hello": "world"}'
    packet = tx.wrap(FrameType.TELEMETRY, payload)
    frame_type, received, seq = rx.unwrap(packet)
    assert frame_type == FrameType.TELEMETRY
    assert received == payload
    assert seq == 0


def test_v2_wrong_key_fails():
    tx, _rx = _paired_v2_envelopes()
    bad = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    bad.install_session_keys(tx_key=generate_key(), rx_key=generate_key())
    packet = tx.wrap(FrameType.COMMAND, b"secret")
    with pytest.raises(AirLinkAuthError):
        bad.unwrap(packet)


def test_v2_tampered_ciphertext_fails():
    tx, rx = _paired_v2_envelopes()
    packet = bytearray(tx.wrap(FrameType.COMMAND, b"1234567890"))
    packet[HEADER_SIZE + 5] ^= 0x01
    with pytest.raises(AirLinkAuthError):
        rx.unwrap(bytes(packet))


def test_v2_tampered_header_fails():
    tx, rx = _paired_v2_envelopes()
    packet = bytearray(tx.wrap(FrameType.COMMAND, b"payload"))
    packet[14] ^= 0x01  # a timestamp byte inside the header (AAD)
    with pytest.raises(AirLinkAuthError):
        rx.unwrap(bytes(packet))


def test_v2_truncated_packet_fails():
    tx, rx = _paired_v2_envelopes()
    packet = tx.wrap(FrameType.COMMAND, b"payload")
    truncated = packet[: HEADER_SIZE + GCM_TAG_SIZE - 1]
    with pytest.raises(AirLinkFormatError):
        rx.unwrap(truncated)


def test_v2_empty_payload():
    tx, rx = _paired_v2_envelopes()
    packet = tx.wrap(FrameType.HEARTBEAT, b"")
    frame_type, payload, seq = rx.unwrap(packet)
    assert frame_type == FrameType.HEARTBEAT
    assert payload == b""
    assert seq == 0


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------

def test_v2_replay_rejected():
    tx, rx = _paired_v2_envelopes()
    packet = tx.wrap(FrameType.COMMAND, b"move")
    rx.unwrap(packet)
    with pytest.raises(AirLinkReplayError):
        rx.unwrap(packet)


def test_v2_sequence_gap_accepted():
    tx, rx = _paired_v2_envelopes()
    p1 = tx.wrap(FrameType.COMMAND, b"one")
    tx.wrap(FrameType.COMMAND, b"lost")
    p3 = tx.wrap(FrameType.COMMAND, b"three")
    rx.unwrap(p1)
    rx.unwrap(p3)


def test_v2_out_of_window_rejected():
    tx, rx = _paired_v2_envelopes()
    packets = [tx.wrap(FrameType.COMMAND, f"m{i}".encode()) for i in range(200)]
    rx.unwrap(packets[0])
    for p in packets[1:150]:
        rx.unwrap(p)
    with pytest.raises(AirLinkReplayError):
        rx.unwrap(packets[0])


# ---------------------------------------------------------------------------
# Safety requirements
# ---------------------------------------------------------------------------

def test_v2_directional_keys_must_differ():
    env = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    same_key = generate_key()
    with pytest.raises(AirLinkError):
        env.install_session_keys(tx_key=same_key, rx_key=same_key)


def test_v2_wrong_length_keys_rejected():
    env = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    with pytest.raises(AirLinkError):
        env.install_session_keys(tx_key=b"short", rx_key=generate_key())


def test_v2_cannot_wrap_without_session_keys():
    env = AirLinkEnvelope(generate_key(), version=VERSION_V2)
    with pytest.raises(AirLinkError):
        env.wrap(FrameType.COMMAND, b"x")


def test_v2_install_is_one_way():
    """Cannot re-install keys after a session is established."""
    tx, _rx = _paired_v2_envelopes()
    with pytest.raises(AirLinkError):
        tx.install_session_keys(tx_key=generate_key(), rx_key=generate_key())


# ---------------------------------------------------------------------------
# Overhead and version
# ---------------------------------------------------------------------------

def test_v2_overhead_smaller_than_v1():
    tx, _rx = _paired_v2_envelopes()
    payload = b"x" * 100
    v2_packet = tx.wrap(FrameType.COMMAND, payload)
    v2_overhead = len(v2_packet) - len(payload)
    assert v2_overhead == HEADER_SIZE + GCM_TAG_SIZE

    v1_env = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    v1_packet = v1_env.wrap(FrameType.COMMAND, payload)
    v1_overhead = len(v1_packet) - len(payload)
    assert v1_overhead == HEADER_SIZE + HMAC_SIZE
    assert v2_overhead < v1_overhead


def test_unknown_version_rejected():
    env = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    packet = bytearray(env.wrap(FrameType.COMMAND, b"x"))
    packet[2] = 0x99
    with pytest.raises(AirLinkFormatError):
        env.unwrap(bytes(packet))


# ---------------------------------------------------------------------------
# v1 regression
# ---------------------------------------------------------------------------

def test_v1_still_works_after_v2_defined():
    """Regression — v1 path is untouched."""
    key = generate_key()
    a = AirLinkEnvelope(key)
    b = AirLinkEnvelope(key)
    p = a.wrap(FrameType.TELEMETRY, b"hello")
    ft, payload, seq = b.unwrap(p)
    assert ft == FrameType.TELEMETRY
    assert payload == b"hello"
    assert seq == 0

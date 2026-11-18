"""
Tests for AirLink v2 session state machine.

Covers Commit 3:
    - Full handshake and data roundtrip
    - Legal state transitions (IDLE -> AWAITING_ACK -> ESTABLISHED)
    - Rejection of illegal transitions and role confusion
    - Downgrade guard (v1 data frame in ESTABLISHED)
    - Session close and re-handshake
    - Session TTL and HELLO_ACK timeout
    - Directional key separation
"""
import time

import pytest

from src.agent_runtime.airlink import (
    AirLinkSession,
    SessionState,
    FrameType,
    AirLinkEnvelope,
    AirLinkError,
    AirLinkAuthError,
    AirLinkFormatError,
    VERSION_V1,
    generate_key,
)


def _established_pair(ttl_s=1800.0, hello_timeout_s=30.0):
    """Return (ground, drone) sessions in ESTABLISHED state."""
    psk = generate_key()
    g = AirLinkSession(psk, "ground", session_ttl_s=ttl_s, hello_timeout_s=hello_timeout_s)
    d = AirLinkSession(psk, "drone", session_ttl_s=ttl_s, hello_timeout_s=hello_timeout_s)
    hello = g.initiate()
    _, ack, _ = d.unwrap(hello)
    g.unwrap(ack)
    assert g.state == SessionState.ESTABLISHED
    assert d.state == SessionState.ESTABLISHED
    return g, d


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

def test_handshake_completes():
    g, d = _established_pair()
    assert g.state == SessionState.ESTABLISHED
    assert d.state == SessionState.ESTABLISHED


def test_data_roundtrip_after_handshake():
    g, d = _established_pair()
    pkt = g.wrap(FrameType.COMMAND, b"go to waypoint 2")
    ft, payload, _ = d.unwrap(pkt)
    assert ft == FrameType.COMMAND
    assert payload == b"go to waypoint 2"


def test_bidirectional_data():
    g, d = _established_pair()
    pkt1 = g.wrap(FrameType.COMMAND, b"up")
    pkt2 = d.wrap(FrameType.TELEMETRY, b"ok")
    assert d.unwrap(pkt1)[1] == b"up"
    assert g.unwrap(pkt2)[1] == b"ok"


def test_directional_keys_differ():
    g, d = _established_pair()
    assert g._tx_key != g._rx_key
    assert d._tx_key != d._rx_key


# ---------------------------------------------------------------------------
# Role confusion
# ---------------------------------------------------------------------------

def test_drone_cannot_initiate():
    psk = generate_key()
    d = AirLinkSession(psk, "drone")
    with pytest.raises(AirLinkError):
        d.initiate()


def test_ground_cannot_receive_hello_as_drone():
    """Ground receiving a HELLO from another ground must be rejected."""
    psk = generate_key()
    g1 = AirLinkSession(psk, "ground")
    g2 = AirLinkSession(psk, "ground")
    hello = g1.initiate()
    with pytest.raises(AirLinkError):
        g2.unwrap(hello)


def test_drone_cannot_receive_hello_ack():
    psk = generate_key()
    g = AirLinkSession(psk, "ground")
    d = AirLinkSession(psk, "drone")
    hello = g.initiate()
    _, ack, _ = d.unwrap(hello)
    d2 = AirLinkSession(psk, "drone")
    with pytest.raises(AirLinkError):
        d2.unwrap(ack)


# ---------------------------------------------------------------------------
# State machine strictness
# ---------------------------------------------------------------------------

def test_double_initiate_rejected():
    psk = generate_key()
    g = AirLinkSession(psk, "ground")
    g.initiate()
    with pytest.raises(AirLinkError):
        g.initiate()


def test_cannot_wrap_before_established():
    psk = generate_key()
    g = AirLinkSession(psk, "ground")
    with pytest.raises(AirLinkError):
        g.wrap(FrameType.COMMAND, b"x")


def test_cannot_unwrap_v2_data_before_established():
    psk = generate_key()
    d = AirLinkSession(psk, "drone")
    # Build a v2 envelope independently
    v2_env = AirLinkEnvelope(generate_key(), version=VERSION_V1)
    v2_env.install_session_keys(tx_key=generate_key(), rx_key=generate_key())
    pkt = v2_env.wrap(FrameType.COMMAND, b"x")
    with pytest.raises((AirLinkError, AirLinkFormatError)):
        d.unwrap(pkt)


def test_wrap_rejects_handshake_frames():
    g, _d = _established_pair()
    with pytest.raises(AirLinkError):
        g.wrap(FrameType.HELLO, b"x")
    with pytest.raises(AirLinkError):
        g.wrap(FrameType.SESSION_CLOSE, b"")


def test_drone_rejects_second_hello():
    psk = generate_key()
    g = AirLinkSession(psk, "ground")
    d = AirLinkSession(psk, "drone")
    hello = g.initiate()
    d.unwrap(hello)
    # Drone is now ESTABLISHED; a second HELLO must be refused
    with pytest.raises(AirLinkError):
        d.unwrap(hello)


# ---------------------------------------------------------------------------
# Downgrade guard
# ---------------------------------------------------------------------------

def test_v1_data_frame_rejected_in_established():
    g, d = _established_pair()
    v1_env = AirLinkEnvelope(g._psk, version=VERSION_V1)
    v1_pkt = v1_env.wrap(FrameType.COMMAND, b"downgrade")
    with pytest.raises(AirLinkAuthError):
        d.unwrap(v1_pkt)


# ---------------------------------------------------------------------------
# Close and re-handshake
# ---------------------------------------------------------------------------

def test_close_transitions_to_idle():
    g, d = _established_pair()
    close_pkt = g.close()
    assert g.state == SessionState.IDLE
    d.unwrap(close_pkt)
    assert d.state == SessionState.IDLE


def test_close_zeroes_keys():
    g, _d = _established_pair()
    g.close()
    assert g._tx_key is None
    assert g._rx_key is None
    assert g._eph_priv is None


def test_wrap_after_close_fails():
    g, _d = _established_pair()
    g.close()
    with pytest.raises(AirLinkError):
        g.wrap(FrameType.COMMAND, b"x")


def test_rehandshake_after_close():
    g, d = _established_pair()
    close_pkt = g.close()
    d.unwrap(close_pkt)
    # Both back to IDLE; a fresh handshake must work
    hello = g.initiate()
    _, ack, _ = d.unwrap(hello)
    g.unwrap(ack)
    assert g.state == SessionState.ESTABLISHED
    assert d.state == SessionState.ESTABLISHED
    pkt = g.wrap(FrameType.COMMAND, b"after rekey")
    assert d.unwrap(pkt)[1] == b"after rekey"


# ---------------------------------------------------------------------------
# Expiry
# ---------------------------------------------------------------------------

def test_session_expires():
    g, d = _established_pair(ttl_s=0.01)
    time.sleep(0.03)
    with pytest.raises(AirLinkError) as excinfo:
        g.wrap(FrameType.COMMAND, b"x")
    assert "expired" in str(excinfo.value).lower()
    assert g.state == SessionState.IDLE


def test_hello_timeout():
    psk = generate_key()
    g = AirLinkSession(psk, "ground", hello_timeout_s=0.01)
    g.initiate()
    time.sleep(0.03)
    with pytest.raises(AirLinkError) as excinfo:
        g.wrap(FrameType.COMMAND, b"x")
    assert "did not arrive" in str(excinfo.value).lower()
    assert g.state == SessionState.IDLE


# ---------------------------------------------------------------------------
# PSK mismatch
# ---------------------------------------------------------------------------

def test_psk_mismatch_handshake_fails():
    g = AirLinkSession(generate_key(), "ground")
    d = AirLinkSession(generate_key(), "drone")
    hello = g.initiate()
    with pytest.raises(AirLinkAuthError):
        d.unwrap(hello)

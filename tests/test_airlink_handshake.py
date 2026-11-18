"""
Tests for AirLink v2 handshake message format and X25519 primitives.

These cover Commit 2 only. Session state machine tests are appended
in Commit 3.
"""
import pytest

from src.agent_runtime.airlink.handshake import (
    HandshakeMessage,
    EphemeralKeyPair,
    ROLE_GROUND,
    ROLE_DRONE,
    VALID_ROLES,
    HANDSHAKE_SIZE,
    EPH_PUB_SIZE,
    NONCE_SIZE,
    ROLE_SIZE,
    generate_ephemeral,
    ecdh,
)
from src.agent_runtime.airlink.envelope import (
    AirLinkFormatError,
    generate_key,
)


def _valid_eph_pub() -> bytes:
    return generate_ephemeral().public_bytes


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

def test_role_constants():
    assert ROLE_GROUND == b"GRND"
    assert ROLE_DRONE == b"DRNE"
    assert VALID_ROLES == (b"GRND", b"DRNE")


def test_size_constants():
    assert EPH_PUB_SIZE == 32
    assert NONCE_SIZE == 32
    assert ROLE_SIZE == 4
    assert HANDSHAKE_SIZE == 68


# ---------------------------------------------------------------------------
# Message construction
# ---------------------------------------------------------------------------

def test_handshake_message_constructs():
    msg = HandshakeMessage(
        eph_pub=_valid_eph_pub(),
        nonce=generate_key(),
        role=ROLE_GROUND,
    )
    assert msg.role == ROLE_GROUND
    assert len(msg.eph_pub) == 32
    assert len(msg.nonce) == 32


def test_handshake_message_roundtrip():
    eph_pub = _valid_eph_pub()
    nonce = generate_key()
    msg = HandshakeMessage(eph_pub=eph_pub, nonce=nonce, role=ROLE_DRONE)
    wire = msg.to_bytes()
    assert len(wire) == 68
    rt = HandshakeMessage.from_bytes(wire)
    assert rt.eph_pub == eph_pub
    assert rt.nonce == nonce
    assert rt.role == ROLE_DRONE


def test_to_bytes_layout():
    eph_pub = _valid_eph_pub()
    nonce = generate_key()
    msg = HandshakeMessage(eph_pub=eph_pub, nonce=nonce, role=ROLE_GROUND)
    assert msg.to_bytes() == eph_pub + nonce + ROLE_GROUND


# ---------------------------------------------------------------------------
# Parse validation
# ---------------------------------------------------------------------------

def test_from_bytes_rejects_short():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage.from_bytes(b"short")


def test_from_bytes_rejects_long():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage.from_bytes(b"x" * 100)


def test_from_bytes_rejects_empty():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage.from_bytes(b"")


# ---------------------------------------------------------------------------
# Construction validation
# ---------------------------------------------------------------------------

def test_rejects_wrong_eph_pub_length():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub=b"x" * 31, nonce=generate_key(), role=ROLE_GROUND,
        )


def test_rejects_wrong_nonce_length():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub=_valid_eph_pub(), nonce=b"y" * 33, role=ROLE_GROUND,
        )


def test_rejects_wrong_role_length():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub=_valid_eph_pub(), nonce=generate_key(), role=b"GRN",
        )


def test_rejects_invalid_role_value():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub=_valid_eph_pub(), nonce=generate_key(), role=b"XXXX",
        )


def test_rejects_all_zero_eph_pub():
    """Trivial low-order point — must be rejected before any crypto."""
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub=b"\x00" * 32, nonce=generate_key(), role=ROLE_GROUND,
        )


def test_rejects_all_zero_nonce():
    """Weak HKDF salt — reject eagerly."""
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub=_valid_eph_pub(), nonce=b"\x00" * 32, role=ROLE_GROUND,
        )


def test_rejects_string_instead_of_bytes():
    with pytest.raises(AirLinkFormatError):
        HandshakeMessage(
            eph_pub="not bytes", nonce=generate_key(), role=ROLE_GROUND,
        )


# ---------------------------------------------------------------------------
# X25519 primitives
# ---------------------------------------------------------------------------

def test_generate_ephemeral_returns_valid_keypair():
    kp = generate_ephemeral()
    assert isinstance(kp, EphemeralKeyPair)
    assert len(kp.private_bytes) == 32
    assert len(kp.public_bytes) == 32
    assert kp.public_bytes != b"\x00" * 32


def test_generate_ephemeral_is_random():
    a = generate_ephemeral()
    b = generate_ephemeral()
    assert a.private_bytes != b.private_bytes
    assert a.public_bytes != b.public_bytes


def test_ecdh_is_symmetric():
    """Both sides must compute the same shared secret."""
    a = generate_ephemeral()
    b = generate_ephemeral()
    assert ecdh(a.private_bytes, b.public_bytes) == ecdh(b.private_bytes, a.public_bytes)


def test_ecdh_output_is_32_bytes():
    a = generate_ephemeral()
    b = generate_ephemeral()
    assert len(ecdh(a.private_bytes, b.public_bytes)) == 32


def test_ecdh_is_not_all_zeros():
    """Well-behaved X25519 always produces a non-zero secret for valid points."""
    a = generate_ephemeral()
    b = generate_ephemeral()
    assert ecdh(a.private_bytes, b.public_bytes) != b"\x00" * 32


def test_ecdh_rejects_all_zero_public_key():
    """X25519 must reject low-order points — cryptography does this."""
    a = generate_ephemeral()
    with pytest.raises((AirLinkFormatError, ValueError)):
        ecdh(a.private_bytes, b"\x00" * 32)


def test_ecdh_rejects_wrong_length_private_key():
    with pytest.raises((AirLinkFormatError, ValueError)):
        ecdh(b"short", _valid_eph_pub())


def test_ecdh_rejects_wrong_length_public_key():
    a = generate_ephemeral()
    with pytest.raises((AirLinkFormatError, ValueError)):
        ecdh(a.private_bytes, b"short")

"""
Handshake message format and X25519 primitives for AirLink v2.

Two responsibilities, kept strictly separate from session.py:

  1. The wire format of the two handshake messages (HELLO, HELLO_ACK).
     Validation happens at construction and at parse: exact lengths,
     known role, non-trivial ephemeral public key, non-trivial nonce.

  2. The X25519 primitives. Generate an ephemeral keypair, compute an
     ECDH shared secret. Low-order points are rejected by
     cryptography's exchange() and wrapped as AirLinkFormatError so
     callers see a single failure class.

The session state machine (session.py) decides WHEN to generate an
ephemeral, WHEN to send HELLO vs HELLO_ACK, and HOW to derive the
directional session keys from the shared secret via HKDF. This module
does none of that.
"""

from dataclasses import dataclass
from typing import NamedTuple

from src.agent_runtime.airlink.envelope import (
    AirLinkError,
    AirLinkFormatError,
)

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ROLE_GROUND = b"GRND"
ROLE_DRONE = b"DRNE"
VALID_ROLES = (ROLE_GROUND, ROLE_DRONE)

EPH_PUB_SIZE = 32
NONCE_SIZE = 32
ROLE_SIZE = 4
HANDSHAKE_SIZE = EPH_PUB_SIZE + NONCE_SIZE + ROLE_SIZE  # 68


# ---------------------------------------------------------------------------
# Ephemeral keypair
# ---------------------------------------------------------------------------

class EphemeralKeyPair(NamedTuple):
    """The two halves of an ephemeral X25519 keypair, both 32 bytes.

    The private half must never leave the process that generated it.
    The public half is the only thing that goes on the wire.
    """
    private_bytes: bytes
    public_bytes: bytes


# ---------------------------------------------------------------------------
# Handshake message
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HandshakeMessage:
    """The wire format of a HELLO or HELLO_ACK frame.

    Fields:
        eph_pub: 32-byte X25519 public key of the sender's ephemeral keypair
        nonce:   32-byte random value contributed to the HKDF salt
        role:    either ROLE_GROUND or ROLE_DRONE

    Validation happens in __post_init__ — invalid messages cannot be
    constructed. This makes it impossible for a caller to accidentally
    create a malformed message and send it on the wire.
    """
    eph_pub: bytes
    nonce: bytes
    role: bytes

    def __post_init__(self) -> None:
        # Type checks first — a str masquerading as bytes is the most
        # common bug in message-handling code.
        for name, val in (
            ("eph_pub", self.eph_pub),
            ("nonce", self.nonce),
            ("role", self.role),
        ):
            if not isinstance(val, (bytes, bytearray)):
                raise AirLinkFormatError(
                    f"HandshakeMessage.{name} must be bytes, got {type(val).__name__}"
                )

        if len(self.eph_pub) != EPH_PUB_SIZE:
            raise AirLinkFormatError(
                f"eph_pub must be {EPH_PUB_SIZE} bytes, got {len(self.eph_pub)}"
            )
        if len(self.nonce) != NONCE_SIZE:
            raise AirLinkFormatError(
                f"nonce must be {NONCE_SIZE} bytes, got {len(self.nonce)}"
            )
        if len(self.role) != ROLE_SIZE:
            raise AirLinkFormatError(
                f"role must be {ROLE_SIZE} bytes, got {len(self.role)}"
            )

        # Trivial low-order point — an attacker sends this to make the
        # shared secret predictable. X25519 spec (RFC 7748) says
        # recipients SHOULD reject when the output is all zeros;
        # rejecting the input here is the earliest possible defence.
        if self.eph_pub == b"\x00" * EPH_PUB_SIZE:
            raise AirLinkFormatError(
                "eph_pub is all zeros — trivial low-order point rejected"
            )

        # All-zero nonce gives no HKDF salt entropy. Not cryptographically
        # catastrophic (ephemerals already provide unpredictability) but
        # rejecting it signals a strict implementation and costs nothing.
        if self.nonce == b"\x00" * NONCE_SIZE:
            raise AirLinkFormatError(
                "nonce is all zeros — refusing weak salt"
            )

        if self.role not in VALID_ROLES:
            raise AirLinkFormatError(
                f"role must be one of {VALID_ROLES!r}, got {self.role!r}"
            )

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------
    def to_bytes(self) -> bytes:
        """Serialise to the 68-byte wire format: eph_pub || nonce || role."""
        return self.eph_pub + self.nonce + self.role

    @classmethod
    def from_bytes(cls, data: bytes) -> "HandshakeMessage":
        """Parse from the 68-byte wire format.

        Raises AirLinkFormatError on any length or validation failure.
        The returned message is guaranteed valid — construction is the
        validation.
        """
        if not isinstance(data, (bytes, bytearray)):
            raise AirLinkFormatError(
                f"HandshakeMessage.from_bytes expects bytes, got {type(data).__name__}"
            )
        if len(data) != HANDSHAKE_SIZE:
            raise AirLinkFormatError(
                f"Handshake must be {HANDSHAKE_SIZE} bytes, got {len(data)}"
            )

        eph_pub = bytes(data[:EPH_PUB_SIZE])
        nonce = bytes(data[EPH_PUB_SIZE:EPH_PUB_SIZE + NONCE_SIZE])
        role = bytes(data[EPH_PUB_SIZE + NONCE_SIZE:])

        # Construction performs all field-level validation.
        return cls(eph_pub=eph_pub, nonce=nonce, role=role)


# ---------------------------------------------------------------------------
# X25519 primitives
# ---------------------------------------------------------------------------

def generate_ephemeral() -> EphemeralKeyPair:
    """Generate a fresh X25519 ephemeral keypair.

    The private bytes are returned to the caller, who is responsible
    for zeroing them once the session is established. Do not persist
    them to disk.
    """
    from cryptography.hazmat.primitives import serialization

    priv = X25519PrivateKey.generate()
    private_bytes = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return EphemeralKeyPair(
        private_bytes=private_bytes,
        public_bytes=public_bytes,
    )


def ecdh(private_bytes: bytes, peer_public_bytes: bytes) -> bytes:
    """Compute the X25519 shared secret.

    Raises AirLinkFormatError if:
      - private_bytes is not 32 bytes
      - peer_public_bytes is not 32 bytes
      - peer_public_bytes is a low-order point (cryptography raises
        ValueError with a clear message; we wrap it as AirLinkFormatError
        so callers see a single failure class)
    """
    try:
        priv = X25519PrivateKey.from_private_bytes(private_bytes)
        peer = X25519PublicKey.from_public_bytes(peer_public_bytes)
        return priv.exchange(peer)
    except ValueError as e:
        raise AirLinkFormatError(f"X25519 exchange failed: {e}") from e

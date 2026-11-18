"""
AirLink session — the v1-to-v2 handshake state machine.

Responsibilities:
  1. Generate an ephemeral keypair and send HELLO (ground only).
  2. Respond to HELLO with HELLO_ACK (drone only).
  3. Derive directional session keys via X25519 + HKDF.
  4. Transition the envelope to v2 with those keys.
  5. Enforce session TTL and HELLO_ACK timeout; re-handshake on expiry.
  6. Reject v1 data frames once established (downgrade attack guard).
  7. Best-effort zero session keys on close.

Threading: not thread-safe. Each AirLinkSession must be used by a
single thread or event loop.

Residual risk: a PSK-only handshake is MITM-able by an attacker who
has the PSK and controls both ephemeral public keys. v2.5 adds Ed25519
static signatures to close this. Documented in AIRLINK.md.
"""

import time
from enum import Enum
from typing import Optional, Tuple

from src.agent_runtime.airlink.envelope import (
    AirLinkEnvelope,
    AirLinkError,
    AirLinkAuthError,
    AirLinkFormatError,
    FrameType,
    VERSION_V1,
    VERSION_V2,
    KEY_SIZE,
    generate_key,
)
from src.agent_runtime.airlink.handshake import (
    HandshakeMessage,
    ROLE_GROUND,
    ROLE_DRONE,
    generate_ephemeral,
    ecdh,
)


DEFAULT_SESSION_TTL_S = 1800.0
DEFAULT_HELLO_TIMEOUT_S = 30.0


class SessionState(str, Enum):
    IDLE = "idle"
    AWAITING_ACK = "awaiting_ack"
    ESTABLISHED = "established"


class AirLinkSession:
    """The v1-to-v2 handshake state machine and the v2 data plane."""

    def __init__(
        self,
        psk: bytes,
        role: str,
        session_ttl_s: float = DEFAULT_SESSION_TTL_S,
        hello_timeout_s: float = DEFAULT_HELLO_TIMEOUT_S,
    ):
        if role not in ("ground", "drone"):
            raise AirLinkError("role must be 'ground' or 'drone'")
        if not isinstance(psk, (bytes, bytearray)):
            raise AirLinkError("psk must be bytes")
        if len(psk) != KEY_SIZE:
            raise AirLinkError(
                f"PSK must be {KEY_SIZE} bytes, got {len(psk)}"
            )

        self._psk = bytes(psk)
        self._role = role
        self._state = SessionState.IDLE
        self._envelope = AirLinkEnvelope(self._psk, version=VERSION_V1)
        self._session_ttl_s = float(session_ttl_s)
        self._hello_timeout_s = float(hello_timeout_s)

        self._tx_key: Optional[bytes] = None
        self._rx_key: Optional[bytes] = None
        self._eph_priv: Optional[bytes] = None
        self._eph_pub: Optional[bytes] = None
        self._our_nonce: Optional[bytes] = None
        self._peer_nonce: Optional[bytes] = None
        self._established_at: float = 0.0
        self._hello_sent_at: float = 0.0

    # ------------------------------------------------------------------
    # Public state
    # ------------------------------------------------------------------

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def role(self) -> str:
        return self._role

    # ------------------------------------------------------------------
    # Ground: initiate
    # ------------------------------------------------------------------

    def initiate(self) -> bytes:
        if self._role != "ground":
            raise AirLinkError(
                f"Only the ground station initiates "
                f"(this side is {self._role})"
            )
        if self._state != SessionState.IDLE:
            raise AirLinkError(
                f"Cannot initiate in state {self._state.value}; "
                "session must be closed first"
            )

        kp = generate_ephemeral()
        self._eph_priv = kp.private_bytes
        self._eph_pub = kp.public_bytes
        self._our_nonce = generate_key()
        self._peer_nonce = None

        msg = HandshakeMessage(
            eph_pub=self._eph_pub,
            nonce=self._our_nonce,
            role=ROLE_GROUND,
        ).to_bytes()

        pkt = self._envelope.wrap(FrameType.HELLO, msg)
        self._state = SessionState.AWAITING_ACK
        self._hello_sent_at = time.time()
        return pkt

    # ------------------------------------------------------------------
    # Data plane
    # ------------------------------------------------------------------

    def wrap(self, frame_type: FrameType, payload: bytes) -> bytes:
        self._check_expiry()
        if self._state != SessionState.ESTABLISHED:
            raise AirLinkError(
                f"Cannot send data in state {self._state.value}; "
                "handshake must complete first"
            )
        if frame_type in (
            FrameType.HELLO, FrameType.HELLO_ACK, FrameType.SESSION_CLOSE,
        ):
            raise AirLinkError(
                f"{frame_type.name} cannot be sent via wrap(); "
                "use initiate() or close()"
            )
        return self._envelope.wrap(frame_type, payload)

    def unwrap(self, data: bytes) -> Tuple[FrameType, bytes, int]:
        """
        Process an incoming packet.

        Returns (frame_type, payload, seq):
          - Data frame:     payload is the decrypted plaintext.
          - HELLO:          payload is the wrapped HELLO_ACK to send back.
          - HELLO_ACK:      payload is b"".
          - SESSION_CLOSE:  payload is b"".
        """
        if len(data) < 4:
            raise AirLinkFormatError("Packet too short")
        version = data[2]
        ftype_raw = data[3]
        try:
            ftype = FrameType(ftype_raw)
        except ValueError:
            raise AirLinkFormatError(f"Unknown frame type: {ftype_raw}")

        if ftype in (FrameType.HELLO, FrameType.HELLO_ACK):
            if version != VERSION_V1:
                raise AirLinkFormatError(
                    f"{ftype.name} must be v1 HMAC, got v{version}"
                )
            return self._handle_handshake(data, ftype)

        if ftype == FrameType.SESSION_CLOSE:
            self._envelope.unwrap(data)   # validate first
            self._zero_keys()
            self._state = SessionState.IDLE
            return FrameType.SESSION_CLOSE, b"", 0

        if version == VERSION_V1:
            if self._state == SessionState.ESTABLISHED:
                raise AirLinkAuthError(
                    "v1 data frame rejected in established v2 session "
                    "(downgrade attack)"
                )
            return self._envelope.unwrap(data)

        if version == VERSION_V2:
            self._check_expiry()
            if self._state != SessionState.ESTABLISHED:
                raise AirLinkError(
                    f"v2 data frame received in state {self._state.value}"
                )
            return self._envelope.unwrap(data)

        raise AirLinkFormatError(f"Unknown version: {version}")

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------

    def close(self) -> bytes:
        if self._state != SessionState.ESTABLISHED:
            raise AirLinkError(
                f"Cannot close: session is {self._state.value}, "
                "not established"
            )
        pkt = self._envelope.wrap(FrameType.SESSION_CLOSE, b"")
        self._zero_keys()
        self._state = SessionState.IDLE
        return pkt

    # ------------------------------------------------------------------
    # Handshake internals
    # ------------------------------------------------------------------

    def _handle_handshake(
        self, data: bytes, ftype: FrameType,
    ) -> Tuple[FrameType, bytes, int]:
        frame_type, payload, seq = self._envelope.unwrap(data)
        if frame_type != ftype:
            raise AirLinkFormatError(
                f"Frame type mismatch: outer {ftype.name}, "
                f"inner {frame_type.name}"
            )
        if ftype == FrameType.HELLO:
            return self._handle_hello(payload, seq)
        if ftype == FrameType.HELLO_ACK:
            return self._handle_hello_ack(payload, seq)
        raise AirLinkFormatError(f"Unexpected handshake frame: {ftype}")

    def _handle_hello(
        self, payload: bytes, seq: int,
    ) -> Tuple[FrameType, bytes, int]:
        if self._role != "drone":
            raise AirLinkError(
                f"Only the drone responds to HELLO "
                f"(this side is {self._role})"
            )
        if self._state != SessionState.IDLE:
            raise AirLinkError(
                f"HELLO received in state {self._state.value}; "
                "session already open"
            )
        peer = HandshakeMessage.from_bytes(payload)
        if peer.role != ROLE_GROUND:
            raise AirLinkError(
                f"HELLO from non-ground peer (role={peer.role!r})"
            )

        kp = generate_ephemeral()
        self._eph_priv = kp.private_bytes
        self._eph_pub = kp.public_bytes
        self._our_nonce = generate_key()
        self._peer_nonce = peer.nonce

        shared = ecdh(self._eph_priv, peer.eph_pub)
        tx, rx = self._derive_keys(shared)

        ack_payload = HandshakeMessage(
            eph_pub=self._eph_pub,
            nonce=self._our_nonce,
            role=ROLE_DRONE,
        ).to_bytes()

        # The ACK travels in v1 HMAC, so wrap BEFORE switching to v2.
        ack_pkt = self._envelope.wrap(FrameType.HELLO_ACK, ack_payload)

        self._tx_key = tx
        self._rx_key = rx
        self._envelope.install_session_keys(tx_key=tx, rx_key=rx)
        self._state = SessionState.ESTABLISHED
        self._established_at = time.time()

        return FrameType.HELLO, ack_pkt, seq

    def _handle_hello_ack(
        self, payload: bytes, seq: int,
    ) -> Tuple[FrameType, bytes, int]:
        if self._role != "ground":
            raise AirLinkError(
                f"Only the ground receives HELLO_ACK "
                f"(this side is {self._role})"
            )
        if self._state != SessionState.AWAITING_ACK:
            raise AirLinkError(
                f"HELLO_ACK received in state {self._state.value}"
            )
        peer = HandshakeMessage.from_bytes(payload)
        if peer.role != ROLE_DRONE:
            raise AirLinkError(
                f"HELLO_ACK from non-drone peer (role={peer.role!r})"
            )

        self._peer_nonce = peer.nonce
        shared = ecdh(self._eph_priv, peer.eph_pub)
        tx, rx = self._derive_keys(shared)

        self._tx_key = tx
        self._rx_key = rx
        self._envelope.install_session_keys(tx_key=tx, rx_key=rx)
        self._state = SessionState.ESTABLISHED
        self._established_at = time.time()

        return FrameType.HELLO_ACK, b"", seq

    # ------------------------------------------------------------------
    # Key derivation
    # ------------------------------------------------------------------

    def _derive_keys(self, shared: bytes) -> Tuple[bytes, bytes]:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        if self._role == "ground":
            salt = self._our_nonce + self._peer_nonce
            tx_info, rx_info = b"zukointel-g2d", b"zukointel-d2g"
        else:  # drone
            salt = self._peer_nonce + self._our_nonce
            tx_info, rx_info = b"zukointel-d2g", b"zukointel-g2d"

        ikm = shared + self._psk

        def derive(info: bytes) -> bytes:
            return HKDF(
                algorithm=hashes.SHA256(),
                length=KEY_SIZE,
                salt=salt,
                info=info,
            ).derive(ikm)

        return derive(tx_info), derive(rx_info)

    # ------------------------------------------------------------------
    # Expiry
    # ------------------------------------------------------------------

    def _check_expiry(self) -> None:
        if self._state == SessionState.AWAITING_ACK:
            age = time.time() - self._hello_sent_at
            if age > self._hello_timeout_s:
                self._zero_keys()
                self._state = SessionState.IDLE
                raise AirLinkError(
                    f"HELLO_ACK did not arrive within "
                    f"{self._hello_timeout_s:.0f}s"
                )
        elif self._state == SessionState.ESTABLISHED:
            age = time.time() - self._established_at
            if age > self._session_ttl_s:
                self._zero_keys()
                self._state = SessionState.IDLE
                raise AirLinkError(
                    f"Session expired after {age:.0f}s "
                    f"(TTL {self._session_ttl_s:.0f}s); "
                    "re-handshake required"
                )

    # ------------------------------------------------------------------
    # Key zeroization
    # ------------------------------------------------------------------

    def _zero_keys(self) -> None:
        # Best-effort overwrite. Python cannot guarantee the OS has not
        # copied the bytes elsewhere; hardware root of trust (v2.5) is
        # the definitive answer.
        for attr in (
            "_tx_key", "_rx_key", "_eph_priv", "_eph_pub",
            "_our_nonce", "_peer_nonce",
        ):
            val = getattr(self, attr, None)
            if val is not None:
                ba = bytearray(val)
                for i in range(len(ba)):
                    ba[i] = 0
                setattr(self, attr, None)
        self._envelope = AirLinkEnvelope(self._psk, version=VERSION_V1)
        self._established_at = 0.0
        self._hello_sent_at = 0.0

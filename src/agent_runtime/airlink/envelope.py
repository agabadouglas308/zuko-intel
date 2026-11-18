"""
AirLink envelope — framing, authentication, replay protection, encryption.

Two versions:

    v1: HMAC-SHA256 authenticated. Replay-protected. No encryption.
        Used for handshake frames only once a session is established.

    v2: AES-GCM-256 encrypted. Authenticated via GCM tag. Replay-protected
        via the same sliding window as v1. Header carried in AAD so any
        header tampering breaks the tag. Directional session keys are
        required (tx != rx) so nonces are never reused across directions.

Session lifecycle:
    1. Both sides start with a v1 envelope sharing the 32-byte PSK.
    2. Handshake (HELLO / HELLO_ACK) is carried in v1 HMAC frames.
    3. On completing the handshake, both sides call
       install_session_keys(tx, rx) which switches the envelope to v2.
    4. All subsequent data frames are v2 AES-GCM packets.

See session.py for the handshake state machine.
"""

import hashlib
import hmac
import os
import struct
import time
from enum import IntEnum
from typing import Optional, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAGIC = b"\x5A\x4B"        # "ZK"
VERSION_V1 = 0x01
VERSION_V2 = 0x02
VERSION = VERSION_V1        # Backward-compat alias

# header: magic(2s) | version(B) | type(B) | flags(B) | seq(Q) | ts_ms(Q) | len(I)
HEADER_FMT = ">2sBBBQQI"
HEADER_SIZE = struct.calcsize(HEADER_FMT)   # 25 bytes with > (no padding)

HMAC_SIZE = 32              # v1 HMAC-SHA256
GCM_TAG_SIZE = 16           # v2 AES-GCM authentication tag
KEY_SIZE = 32

RECEIVE_WINDOW = 64

# Maximum allowed payload size. Protects against attacker-controlled
# length fields before any tag/HMAC computation.
MAX_PAYLOAD = 65535


class FrameType(IntEnum):
    COMMAND = 0x01
    TELEMETRY = 0x02
    HEARTBEAT = 0x03
    APPROVAL = 0x04
    AUDIT = 0x05
    CONTROL = 0x06
    # v2 handshake frame types — only ever carried in v1 HMAC envelopes
    HELLO = 0x10
    HELLO_ACK = 0x11
    SESSION_CLOSE = 0x12


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class AirLinkError(Exception):
    pass


class AirLinkFormatError(AirLinkError):
    """Framing failed — packet is malformed."""


class AirLinkAuthError(AirLinkError):
    """HMAC/GCM verification failed — wrong key or tampered packet."""


class AirLinkReplayError(AirLinkError):
    """Sequence number already seen or too old."""


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------

class AirLinkEnvelope:
    def __init__(self, key: bytes, version: int = VERSION_V1):
        if len(key) != KEY_SIZE:
            raise AirLinkError(f"Key must be {KEY_SIZE} bytes")
        if version not in (VERSION_V1, VERSION_V2):
            raise AirLinkError(f"Unsupported envelope version: {version}")
        self._key = key
        self._version = version

        self._tx_key: Optional[bytes] = None
        self._rx_key: Optional[bytes] = None

        self._send_seq = 0
        self._recv_highest = -1
        self._recv_seen = set()

    # ------------------------------------------------------------------
    # Version transition
    # ------------------------------------------------------------------
    def install_session_keys(self, tx_key: bytes, rx_key: bytes) -> None:
        """Transition this envelope from v1 to v2 with directional keys.

        Raises:
            AirLinkError: keys wrong length, keys identical (nonce reuse
                would be possible), or keys already installed (re-install
                would invalidate a live session).
        """
        if self._version == VERSION_V2:
            raise AirLinkError("Session keys already installed; cannot re-install")
        if len(tx_key) != KEY_SIZE or len(rx_key) != KEY_SIZE:
            raise AirLinkError(f"Session keys must be {KEY_SIZE} bytes")
        if hmac.compare_digest(tx_key, rx_key):
            raise AirLinkError(
                "tx_key and rx_key must differ (directional key separation "
                "is required to prevent nonce reuse across directions)"
            )
        self._tx_key = tx_key
        self._rx_key = rx_key
        self._version = VERSION_V2

    @property
    def version(self) -> int:
        return self._version

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def wrap(self, frame_type: FrameType, payload: bytes) -> bytes:
        if len(payload) > MAX_PAYLOAD:
            raise AirLinkError(
                f"Payload {len(payload)} exceeds MAX_PAYLOAD {MAX_PAYLOAD}"
            )
        if self._version == VERSION_V1:
            return self._wrap_v1(frame_type, payload)
        return self._wrap_v2(frame_type, payload)

    def _wrap_v1(self, frame_type: FrameType, payload: bytes) -> bytes:
        seq = self._send_seq
        self._send_seq += 1
        ts_ms = int(time.time() * 1000)

        header = struct.pack(
            HEADER_FMT,
            MAGIC, VERSION_V1, int(frame_type), 0,
            seq, ts_ms, len(payload),
        )
        body = header + payload
        sig = hmac.new(self._key, body, hashlib.sha256).digest()
        return body + sig

    def _wrap_v2(self, frame_type: FrameType, payload: bytes) -> bytes:
        if self._tx_key is None:
            raise AirLinkError("v2 envelope has no tx key installed")

        seq = self._send_seq
        self._send_seq += 1
        ts_ms = int(time.time() * 1000)

        header = struct.pack(
            HEADER_FMT,
            MAGIC, VERSION_V2, int(frame_type), 0,
            seq, ts_ms, len(payload),
        )

        # 12-byte nonce: 4 zero bytes || 8-byte big-endian seq.
        # The sequence number is monotonic per sender, so the nonce is
        # unique within a session. Combined with directional keys, the
        # same nonce in both directions is safe.
        nonce = bytes(4) + seq.to_bytes(8, "big")

        # The header is passed as AAD, so it is authenticated by the tag.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        ct_and_tag = AESGCM(self._tx_key).encrypt(nonce, payload, header)
        return header + ct_and_tag

    # ------------------------------------------------------------------
    # Receiving
    # ------------------------------------------------------------------
    def unwrap(self, data: bytes) -> Tuple[FrameType, bytes, int]:
        if len(data) < 3:
            raise AirLinkFormatError("Packet too short")
        version = data[2]
        if version == VERSION_V1:
            return self._unwrap_v1(data)
        if version == VERSION_V2:
            return self._unwrap_v2(data)
        raise AirLinkFormatError(f"Unknown version: {version}")

    def _unwrap_v1(self, data: bytes) -> Tuple[FrameType, bytes, int]:
        if len(data) < HEADER_SIZE + HMAC_SIZE:
            raise AirLinkFormatError("v1 packet too short")

        body = data[:-HMAC_SIZE]
        sig = data[-HMAC_SIZE:]

        expected = hmac.new(self._key, body, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            raise AirLinkAuthError("HMAC verification failed")

        try:
            magic, version, ftype, flags, seq, ts_ms, payload_len = struct.unpack(
                HEADER_FMT, body[:HEADER_SIZE]
            )
        except struct.error as e:
            raise AirLinkFormatError(f"Header unpack failed: {e}") from e

        if magic != MAGIC:
            raise AirLinkFormatError(f"Bad magic: {magic!r}")
        if version != VERSION_V1:
            raise AirLinkFormatError(f"Version mismatch: {version}")
        if flags != 0:
            raise AirLinkFormatError(f"Nonzero flags not supported: {flags}")

        payload = body[HEADER_SIZE:]
        if len(payload) != payload_len:
            raise AirLinkFormatError(
                f"Payload length mismatch: declared {payload_len}, "
                f"actual {len(payload)}"
            )

        self._check_and_record_seq(seq)

        try:
            frame = FrameType(ftype)
        except ValueError as e:
            raise AirLinkFormatError(f"Unknown frame type: {ftype}") from e

        return frame, payload, seq

    def _unwrap_v2(self, data: bytes) -> Tuple[FrameType, bytes, int]:
        if self._rx_key is None:
            raise AirLinkError("v2 envelope has no rx key installed")
        if len(data) < HEADER_SIZE + GCM_TAG_SIZE:
            raise AirLinkFormatError("v2 packet too short")

        header = data[:HEADER_SIZE]
        ct_and_tag = data[HEADER_SIZE:]

        try:
            magic, version, ftype, flags, seq, ts_ms, payload_len = struct.unpack(
                HEADER_FMT, header
            )
        except struct.error as e:
            raise AirLinkFormatError(f"Header unpack failed: {e}") from e

        if magic != MAGIC:
            raise AirLinkFormatError(f"Bad magic: {magic!r}")
        if version != VERSION_V2:
            raise AirLinkFormatError(f"Version mismatch: {version}")
        if flags != 0:
            raise AirLinkFormatError(f"Nonzero flags not supported: {flags}")
        if payload_len > MAX_PAYLOAD:
            raise AirLinkFormatError(
                f"Payload length {payload_len} exceeds MAX_PAYLOAD {MAX_PAYLOAD}"
            )

        actual_ct_len = len(ct_and_tag) - GCM_TAG_SIZE
        if actual_ct_len != payload_len:
            raise AirLinkFormatError(
                f"Payload length mismatch: declared {payload_len}, "
                f"actual {actual_ct_len}"
            )

        # Replay rejection happens BEFORE decryption — cheap path for duplicates.
        self._check_and_record_seq(seq)

        nonce = bytes(4) + seq.to_bytes(8, "big")

        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        try:
            plaintext = AESGCM(self._rx_key).decrypt(nonce, ct_and_tag, header)
        except Exception as e:
            # Any decryption failure (InvalidTag, wrong length, etc.) becomes
            # AirLinkAuthError so callers see a single failure class.
            raise AirLinkAuthError(f"GCM authentication failed: {e}") from e

        try:
            frame = FrameType(ftype)
        except ValueError as e:
            raise AirLinkFormatError(f"Unknown frame type: {ftype}") from e

        return frame, plaintext, seq

    # ------------------------------------------------------------------
    # Replay protection (shared by v1 and v2)
    # ------------------------------------------------------------------
    def _check_and_record_seq(self, seq: int) -> None:
        if seq > self._recv_highest:
            self._recv_highest = seq
            self._recv_seen.add(seq)
            self._prune_seen()
            return

        if seq <= self._recv_highest - RECEIVE_WINDOW:
            raise AirLinkReplayError(
                f"Sequence {seq} too old (highest={self._recv_highest})"
            )
        if seq in self._recv_seen:
            raise AirLinkReplayError(f"Sequence {seq} already seen")
        self._recv_seen.add(seq)

    def _prune_seen(self) -> None:
        cutoff = self._recv_highest - RECEIVE_WINDOW
        self._recv_seen = {s for s in self._recv_seen if s > cutoff}

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    def stats(self) -> dict:
        return {
            "version": self._version,
            "send_seq": self._send_seq,
            "recv_highest": self._recv_highest,
            "window_size": RECEIVE_WINDOW,
            "pending_in_window": len(self._recv_seen),
        }


# ---------------------------------------------------------------------------
# Key helpers
# ---------------------------------------------------------------------------

def generate_key() -> bytes:
    """Generate a fresh random 32-byte key."""
    return os.urandom(KEY_SIZE)


def derive_key(passphrase: str, salt: bytes = b"zukointel-v1") -> bytes:
    """Derive a 32-byte key from a passphrase using PBKDF2-HMAC-SHA256."""
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=KEY_SIZE
    )

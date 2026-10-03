"""
AirLink envelope — framing + authentication + replay protection.

See AIRLINK.md for the design rationale.

This module is pure. It does not know about UDP, serial, CAN, MAVLink,
or missions. It takes a payload and produces framed, authenticated bytes,
and vice versa.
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
VERSION = 0x01
HEADER_FMT = ">2sBBBQQI"   # magic(2), version(1), type(1), flags(1), seq(8), ts_ms(8), len(4)
HEADER_SIZE = struct.calcsize(HEADER_FMT)   # 32 bytes
HMAC_SIZE = 32                              # SHA-256
KEY_SIZE = 32                               # 32 bytes

# Sliding window: how far behind the highest seq we still accept.
RECEIVE_WINDOW = 64


class FrameType(IntEnum):
    COMMAND = 0x01
    TELEMETRY = 0x02
    HEARTBEAT = 0x03
    APPROVAL = 0x04
    AUDIT = 0x05
    CONTROL = 0x06


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class AirLinkError(Exception):
    pass


class AirLinkFormatError(AirLinkError):
    """Framing failed — packet is malformed."""


class AirLinkAuthError(AirLinkError):
    """HMAC verification failed — wrong key or tampered packet."""


class AirLinkReplayError(AirLinkError):
    """Sequence number already seen or too old."""


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------

class AirLinkEnvelope:
    def __init__(self, key: bytes):
        if len(key) != KEY_SIZE:
            raise AirLinkError(f"Key must be {KEY_SIZE} bytes")
        self._key = key

        self._send_seq = 0
        self._recv_highest = -1
        self._recv_seen = set()

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def wrap(self, frame_type: FrameType, payload: bytes) -> bytes:
        """Wrap a payload into a signed envelope."""
        seq = self._send_seq
        self._send_seq += 1

        ts_ms = int(time.time() * 1000)

        header = struct.pack(
            HEADER_FMT,
            MAGIC,
            VERSION,
            int(frame_type),
            0,                  # flags
            seq,
            ts_ms,
            len(payload),
        )

        body = header + payload
        sig = hmac.new(self._key, body, hashlib.sha256).digest()
        return body + sig

    # ------------------------------------------------------------------
    # Receiving
    # ------------------------------------------------------------------
    def unwrap(self, data: bytes) -> Tuple[FrameType, bytes, int]:
        """
        Verify and parse an envelope.

        Returns (frame_type, payload, sequence_number).
        Raises AirLinkFormatError, AirLinkAuthError, or AirLinkReplayError.
        """
        if len(data) < HEADER_SIZE + HMAC_SIZE:
            raise AirLinkFormatError("Packet too short")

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
        if version != VERSION:
            raise AirLinkFormatError(f"Unsupported version: {version}")
        if flags != 0:
            raise AirLinkFormatError(f"Nonzero flags not supported: {flags}")

        payload = body[HEADER_SIZE:]
        if len(payload) != payload_len:
            raise AirLinkFormatError(
                f"Payload length mismatch: declared {payload_len}, actual {len(payload)}"
            )

        # Replay / ordering check
        self._check_and_record_seq(seq)

        try:
            frame = FrameType(ftype)
        except ValueError as e:
            raise AirLinkFormatError(f"Unknown frame type: {ftype}") from e

        return frame, payload, seq

    # ------------------------------------------------------------------
    # Replay protection
    # ------------------------------------------------------------------
    def _check_and_record_seq(self, seq: int) -> None:
        if seq > self._recv_highest:
            # Advance the window
            self._recv_highest = seq
            self._recv_seen.add(seq)
            self._prune_seen()
            return

        # Old or duplicate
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
    """
    Derive a 32-byte key from a passphrase using PBKDF2-HMAC-SHA256.

    This is a convenience for development and for provisioning. In
    production, keys are provisioned from a secure element, not derived
    from a passphrase.
    """
    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=KEY_SIZE
    )

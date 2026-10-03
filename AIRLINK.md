# ZukoIntel Air-Link Protocol

This document specifies the protocol that carries commands and telemetry
between the ground station and the Flight Agent over an RF link.

It exists to answer a specific critique from a defense review:

> Standard MAVLink has weak authentication. An adversary who captures
> the RF link can read, replay, or spoof every packet.

ZukoIntel's answer is layered:

  1. **Never put MAVLink on the air directly.** MAVLink travels only
     over the wired link between the companion computer and the flight
     controller (UART, Ethernet, or CAN).
  2. **Wrap all air traffic in an authenticated envelope.** The envelope
     provides framing, monotonic sequence numbers, and a message
     authentication code (HMAC-SHA256).
  3. **Inside the envelope, use a compact binary payload.** Not
     MAVLink. Mission updates, approval decisions, and telemetry go
     as JSON or Protobuf, depending on bandwidth.
  4. **Encryption is added on top as a second layer.** The envelope is
     authenticated today. Encryption (AES-GCM with X25519 key exchange)
     is specified but not implemented in v1.

## Envelope Format

    +--------+--------+--------+--------+
    | magic  | version|  type  | flags  |
    | 2 bytes| 1 byte | 1 byte | 1 byte |
    +--------+--------+--------+--------+
    |            sequence number         |
    |              8 bytes (u64 BE)      |
    +------------------------------------+
    |            timestamp (ms)          |
    |              8 bytes (u64 BE)      |
    +------------------------------------+
    |          payload length            |
    |              4 bytes (u32 BE)      |
    +------------------------------------+
    |              payload               |
    |         (length bytes)             |
    +------------------------------------+
    |                HMAC                |
    |           32 bytes (SHA-256)       |
    +------------------------------------+

    magic:      0x5A 0x4B  ("ZK")
    version:    0x01
    type:       frame type (see below)
    flags:      reserved (must be 0 in v1)
    sequence:   monotonic per sender; receivers reject non-increasing
    timestamp:  sender clock, ms since epoch
    payload:    opaque bytes; type tells the receiver how to parse
    hmac:       HMAC-SHA256 over everything before it (including header)

## Frame Types

    0x01  COMMAND      ground -> drone  (approved mission task)
    0x02  TELEMETRY    drone -> ground  (state snapshot)
    0x03  HEARTBEAT    both directions  (liveness)
    0x04  APPROVAL     ground -> drone  (approved / denied)
    0x05  AUDIT        both directions  (mission event record)
    0x06  CONTROL      ground -> drone  (pause, resume, abort, rtl)

## Security Properties

Provided by v1 (HMAC envelope):

- **Authenticity.** Both sides share a pre-provisioned key. Any packet
  not signed with that key is dropped.
- **Integrity.** Any modification to any byte invalidates the HMAC.
- **Anti-replay.** Monotonic sequence numbers + a sliding receive
  window reject duplicates and re-orderings.
- **No confidentiality.** Payload is still readable on the air. This is
  acceptable for a first prototype but not for defence deployment.

Provided by v2 (production target):

- **Confidentiality.** AES-GCM-256 with a per-session key derived from
  X25519 ECDH. The envelope remains the same; the payload is encrypted
  before being placed inside it.
- **Forward secrecy.** Session keys are ephemeral.
- **Key rotation.** Session keys rotate every N minutes.

## Deployment Topologies

Ground <--envelope--> Radio <--envelope--> Drone

The envelope is end-to-end between ground and drone. The radio in the
middle sees only ciphertext (in v2) or HMAC'd plaintext (in v1).

For a dual-link deployment (radio + cellular), the envelope is
identical on both links. A packet captured on one link cannot be
replayed on the other, because the sequence numbers are shared.

## Threat Model

| Threat             | Mitigation                                      |
|--------------------|-------------------------------------------------|
| Eavesdropping      | v2 (AES-GCM). v1 exposes content but not keys. |
| Replay             | Monotonic sequence + sliding window.            |
| Injection          | HMAC; adversary cannot forge without the key.   |
| Bit-flipping       | HMAC covers the whole envelope.                 |
| DoS (packet flood) | Rate limiting at the transport + watchdog.      |
| Key compromise     | Rotate session keys (v2). Pre-provisioning is  |
|                    | the residual risk — handled by hardware.        |

## Key Provisioning (v1)

The shared HMAC key is a 32-byte value pre-provisioned on both sides.
It never travels over the air. In a real deployment, it is loaded from
a secure element on the companion and from an operator-held key file
on the ground. Key rotation is manual in v1 and automatic in v2.

## Why This Design

Three reasons we chose an envelope + HMAC rather than modifying
MAVLink itself:

1. **MAVLink 2 signing is weak.** 48-bit signature, shared key, no
   replay protection beyond a single timestamp field. It is designed
   to prevent accidents, not attacks.
2. **The envelope is transport-agnostic.** It works over UDP, serial,
   CAN, or any future link. MAVLink stays where it belongs — on the
   wired companion-to-flight-controller link.
3. **It composes.** v1 gives authenticity. v2 adds confidentiality.
   v3 adds forward secrecy. Each layer is additive, and none of them
   require rewriting the mission engine, the PCS, or the governance
   layer.

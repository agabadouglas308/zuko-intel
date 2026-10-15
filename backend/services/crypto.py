"""
Envelope encryption for secrets at rest.

Design:
    - One Key Encryption Key (KEK), 32 bytes, base64-encoded, in env
      as ZUKO_KEK.
    - AES-256-GCM per-secret encryption. Random 12-byte nonce per write.
    - Storage format: "<v>:<b64(nonce)>:<b64(ciphertext||tag)>"
        "v1:"     - encrypted with current scheme
        "plain:"  - explicitly stored in cleartext (dev only)
        ""        - legacy unprefixed plaintext, treated as-is on read
    - The version prefix lets future rotations interpret old rows.

Threat model:
    - Protects against DB-backup leak, replica access, dev-copy leak.
    - Does NOT protect against an attacker with both DB read AND env
      read (they have the KEK). That is the point of a KEK.

Failure behavior:
    - KEK unset, DEBUG=true  -> cipher runs in dev mode (plain: prefix),
      warning logged once at first use.
    - KEK unset, DEBUG=false -> get_cipher() raises CipherError. Callers
      handle it at the SSO write/read path so the rest of the platform
      keeps working.
"""

import base64
import logging
import os
import threading
from typing import Optional

logger = logging.getLogger("crypto")

KEK_ENV_VAR = "ZUKO_KEK"
KEK_BYTES = 32
NONCE_BYTES = 12
V1_PREFIX = "v1:"
PLAIN_PREFIX = "plain:"


class CipherError(Exception):
    """Raised for malformed ciphertext, wrong KEK, or missing KEK."""


class SecretsCipher:
    def __init__(self, kek_b64: Optional[str], debug: bool):
        self._dev_mode = False
        self._key: Optional[bytes] = None

        if not kek_b64:
            if debug:
                logger.warning(
                    "ZUKO_KEK is not set. Secrets will be stored with a "
                    "'plain:' prefix (dev mode). Set ZUKO_KEK before "
                    "production use."
                )
                self._dev_mode = True
                return
            raise CipherError(
                "ZUKO_KEK is required when DEBUG=false. Generate one with: "
                "python3 -c 'import os,base64; "
                "print(base64.b64encode(os.urandom(32)).decode())'"
            )

        try:
            raw = base64.b64decode(kek_b64, validate=True)
        except Exception as e:
            raise CipherError(f"ZUKO_KEK is not valid base64: {e}") from e
        if len(raw) != KEK_BYTES:
            raise CipherError(
                f"ZUKO_KEK must decode to {KEK_BYTES} bytes, got {len(raw)}"
            )
        self._key = raw

    @property
    def enabled(self) -> bool:
        return self._key is not None

    def encrypt(self, plaintext: Optional[str]) -> Optional[str]:
        if plaintext is None:
            return None
        if plaintext.startswith(V1_PREFIX) or plaintext.startswith(PLAIN_PREFIX):
            # Already wrapped - do not double-wrap.
            return plaintext
        if self._dev_mode or self._key is None:
            return f"{PLAIN_PREFIX}{plaintext}"

        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = os.urandom(NONCE_BYTES)
        ct = AESGCM(self._key).encrypt(nonce, plaintext.encode("utf-8"), None)
        return (
            f"{V1_PREFIX}{base64.b64encode(nonce).decode()}:"
            f"{base64.b64encode(ct).decode()}"
        )

    def decrypt(self, stored: Optional[str]) -> Optional[str]:
        if stored is None:
            return None
        if stored.startswith(V1_PREFIX):
            if self._key is None:
                raise CipherError(
                    "Cannot decrypt a v1: value without ZUKO_KEK set."
                )
            rest = stored[len(V1_PREFIX):]
            try:
                nonce_b64, ct_b64 = rest.split(":", 1)
                nonce = base64.b64decode(nonce_b64)
                ct = base64.b64decode(ct_b64)
            except Exception as e:
                raise CipherError(f"malformed v1: ciphertext: {e}") from e
            if len(nonce) != NONCE_BYTES:
                raise CipherError(f"v1: nonce must be {NONCE_BYTES} bytes")
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            try:
                pt = AESGCM(self._key).decrypt(nonce, ct, None)
            except Exception as e:
                raise CipherError(
                    f"v1: decryption failed (wrong KEK?): {e}"
                ) from e
            return pt.decode("utf-8")
        if stored.startswith(PLAIN_PREFIX):
            return stored[len(PLAIN_PREFIX):]
        # Legacy: no prefix -> treat as plaintext.
        return stored

    @staticmethod
    def is_encrypted(stored: Optional[str]) -> bool:
        return bool(stored) and stored.startswith(V1_PREFIX)


# ---------------------------------------------------------------------
# Lazy singleton - importing this module must not fail if KEK is absent.
# ---------------------------------------------------------------------

_cipher: Optional[SecretsCipher] = None
_lock = threading.Lock()


def _build() -> SecretsCipher:
    from backend.config import settings
    return SecretsCipher(
        kek_b64=os.getenv(KEK_ENV_VAR),
        debug=settings.DEBUG,
    )


def get_cipher() -> SecretsCipher:
    """Return the process-wide SecretsCipher (built on first use)."""
    global _cipher
    if _cipher is None:
        with _lock:
            if _cipher is None:
                _cipher = _build()
    return _cipher

"""Tests for backend.services.crypto.SecretsCipher."""
import base64

import pytest

from backend.services.crypto import (
    CipherError,
    SecretsCipher,
    PLAIN_PREFIX,
    V1_PREFIX,
    NONCE_BYTES,
)


def _kek() -> str:
    return base64.b64encode(b"0123456789abcdef0123456789abcdef").decode()


# ---------------------------------------------------------------------------
# Enabled mode (real KEK)
# ---------------------------------------------------------------------------

def test_roundtrip():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    ct = c.encrypt("s3cret-value")
    assert ct.startswith(V1_PREFIX)
    assert c.decrypt(ct) == "s3cret-value"
    assert c.enabled


def test_encrypt_is_nondeterministic():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    a = c.encrypt("same")
    b = c.encrypt("same")
    assert a != b
    assert c.decrypt(a) == c.decrypt(b) == "same"


def test_wrong_kek_fails():
    k1 = base64.b64encode(b"a" * 32).decode()
    k2 = base64.b64encode(b"b" * 32).decode()
    c1 = SecretsCipher(kek_b64=k1, debug=False)
    c2 = SecretsCipher(kek_b64=k2, debug=False)
    ct = c1.encrypt("x")
    with pytest.raises(CipherError):
        c2.decrypt(ct)


def test_tampered_ciphertext_fails():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    ct = c.encrypt("hello")
    parts = ct.split(":")
    b64ct = parts[2]
    flipped = bytearray(base64.b64decode(b64ct))
    flipped[0] ^= 0x01
    parts[2] = base64.b64encode(bytes(flipped)).decode()
    tampered = ":".join(parts)
    with pytest.raises(CipherError):
        c.decrypt(tampered)


def test_malformed_v1_raises():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    with pytest.raises(CipherError):
        c.decrypt("v1:not-base64:not-base64")


def test_bad_kek_length():
    bad = base64.b64encode(b"short").decode()
    with pytest.raises(CipherError):
        SecretsCipher(kek_b64=bad, debug=False)


def test_bad_kek_base64():
    with pytest.raises(CipherError):
        SecretsCipher(kek_b64="!!!not-base64!!!", debug=False)


def test_none_passthrough():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    assert c.encrypt(None) is None
    assert c.decrypt(None) is None


def test_double_wrap_prevented():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    once = c.encrypt("x")
    twice = c.encrypt(once)
    assert twice == once


def test_is_encrypted():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    assert c.is_encrypted(c.encrypt("x"))
    assert not c.is_encrypted("plain:y")
    assert not c.is_encrypted("no-prefix")
    assert not c.is_encrypted(None)


# ---------------------------------------------------------------------------
# Dev mode (no KEK)
# ---------------------------------------------------------------------------

def test_dev_mode_uses_plain_prefix():
    c = SecretsCipher(kek_b64=None, debug=True)
    assert not c.enabled
    stored = c.encrypt("mypassword")
    assert stored == f"{PLAIN_PREFIX}mypassword"
    assert c.decrypt(stored) == "mypassword"


def test_dev_mode_rejects_prod():
    with pytest.raises(CipherError):
        SecretsCipher(kek_b64=None, debug=False)


# ---------------------------------------------------------------------------
# Legacy compat
# ---------------------------------------------------------------------------

def test_legacy_unprefixed_value_reads_as_plaintext():
    c = SecretsCipher(kek_b64=_kek(), debug=False)
    assert c.decrypt("old-raw-secret") == "old-raw-secret"
    assert c.decrypt(f"{PLAIN_PREFIX}explicit") == "explicit"

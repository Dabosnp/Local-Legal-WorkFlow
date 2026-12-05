"""Application-level field encryption prototype (ADR 003).

Sensitive values are encrypted with AES-256-GCM before they reach SQLite, so the
plaintext never lands in the database file, WAL, journal or temporary files.
Error messages and ``repr`` never contain key material or plaintext.
"""

import base64
import binascii
import hashlib
import hmac
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

FORMAT_VERSION = 1
_NONCE_LEN = 12
_TAG_LEN = 16
_KEY_LEN = 32
_ENC_INFO = b"llw/field-enc/v1"
_BLIND_INFO = b"llw/blind-index/v1"


class DecryptionError(Exception):
    """Raised when a blob cannot be decrypted. The message is deliberately generic."""

    def __init__(self) -> None:
        super().__init__("decryption failed")


class TextEncodingError(ValueError):
    """Raised when text cannot be encoded as UTF-8. The message never contains the text."""

    def __init__(self) -> None:
        super().__init__("text is not valid UTF-8")


class KeyFileError(Exception):
    """Raised when the key file is malformed. The message never contains the value."""


def load_key(path: Path) -> bytes:
    """Read a key file holding the base64 encoding of 32 bytes (BOM and whitespace ignored)."""
    raw = path.read_bytes().removeprefix(b"\xef\xbb\xbf")
    cleaned = b"".join(raw.split())
    try:
        key = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError):
        raise KeyFileError("key file is not valid base64") from None
    if len(key) != _KEY_LEN:
        raise KeyFileError(f"key must decode to {_KEY_LEN} bytes")
    return key


def _utf8(text: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        # The original exception carries the text in `.object`: do not chain it.
        raise TextEncodingError from None


def _derive(master_key: bytes, info: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=_KEY_LEN, salt=None, info=info).derive(master_key)


class FieldCipher:
    """Encrypts text fields and computes blind indexes from one master key."""

    def __init__(self, master_key: bytes) -> None:
        if len(master_key) != _KEY_LEN:
            raise KeyFileError(f"key must be {_KEY_LEN} bytes")
        self._master_key = master_key
        self._aead = AESGCM(_derive(master_key, _ENC_INFO))
        self._blind_key = _derive(master_key, _BLIND_INFO)

    def __repr__(self) -> str:
        return "FieldCipher(<redacted>)"

    def derive_subkey(self, info: bytes) -> bytes:
        """HKDF subkey for another purpose (e.g. the audit chain), separated by `info`."""
        return _derive(self._master_key, info)

    def encrypt(self, plaintext: str, *, aad: str) -> bytes:
        """Encrypt `plaintext`. `aad` should hold `table.column` and the row primary key."""
        header = bytes([FORMAT_VERSION])
        nonce = os.urandom(_NONCE_LEN)
        # The version byte is part of the authenticated data: the v1 format is frozen.
        body = self._aead.encrypt(nonce, _utf8(plaintext), header + _utf8(aad))
        return header + nonce + body

    def decrypt(self, blob: bytes, *, aad: str) -> str:
        if len(blob) < 1 + _NONCE_LEN + _TAG_LEN or blob[0] != FORMAT_VERSION:
            raise DecryptionError
        header = blob[:1]
        nonce = blob[1 : 1 + _NONCE_LEN]
        try:
            aad_bytes = header + _utf8(aad)
        except TextEncodingError:
            raise DecryptionError from None
        try:
            plain = self._aead.decrypt(nonce, blob[1 + _NONCE_LEN :], aad_bytes)
            return plain.decode("utf-8")
        except (InvalidTag, UnicodeDecodeError):
            raise DecryptionError from None

    def blind_index(self, value: str, *, context: str) -> bytes:
        """Deterministic keyed hash for equality lookups, separated per context.

        The caller normalizes `value` first (ADR 003: NFC, and case when appropriate).
        """
        if "\x00" in context:
            raise ValueError("invalid blind index context")
        message = _utf8(context) + b"\x00" + _utf8(value)
        return hmac.new(self._blind_key, message, hashlib.sha256).digest()

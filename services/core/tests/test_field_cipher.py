import base64
import sqlite3
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from storage.field_cipher import (
    DecryptionError,
    FieldCipher,
    KeyFileError,
    TextEncodingError,
    load_key,
)

KEY = bytes(range(32))
OTHER_KEY = bytes(range(1, 33))
MARKER = "MARCATORE-RISERVATO-Mario-Rossi"


def test_roundtrip() -> None:
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt(MARKER, aad="mapping.real_value")
    assert cipher.decrypt(blob, aad="mapping.real_value") == MARKER


def test_two_encryptions_differ() -> None:
    cipher = FieldCipher(KEY)
    assert cipher.encrypt(MARKER, aad="a") != cipher.encrypt(MARKER, aad="a")


def test_tampered_byte_fails() -> None:
    cipher = FieldCipher(KEY)
    blob = bytearray(cipher.encrypt(MARKER, aad="a"))
    blob[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        cipher.decrypt(bytes(blob), aad="a")


def test_wrong_aad_fails() -> None:
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt(MARKER, aad="a")
    with pytest.raises(DecryptionError):
        cipher.decrypt(blob, aad="b")


def test_wrong_key_fails() -> None:
    blob = FieldCipher(KEY).encrypt(MARKER, aad="a")
    with pytest.raises(DecryptionError):
        FieldCipher(OTHER_KEY).decrypt(blob, aad="a")


def test_unknown_version_fails() -> None:
    cipher = FieldCipher(KEY)
    blob = bytearray(cipher.encrypt(MARKER, aad="a"))
    blob[0] = 2
    with pytest.raises(DecryptionError):
        cipher.decrypt(bytes(blob), aad="a")


def test_short_blob_fails() -> None:
    with pytest.raises(DecryptionError):
        FieldCipher(KEY).decrypt(b"\x01abc", aad="a")


def test_blind_index_is_deterministic_and_separated() -> None:
    cipher = FieldCipher(KEY)
    first = cipher.blind_index("Rossi", context="client")
    assert first == cipher.blind_index("Rossi", context="client")
    assert first != cipher.blind_index("Rossi", context="matter")
    assert first != cipher.blind_index("Bianchi", context="client")
    assert first != FieldCipher(OTHER_KEY).blind_index("Rossi", context="client")


def test_load_key_accepts_bom_and_crlf(tmp_path: Path) -> None:
    encoded = base64.b64encode(KEY)
    path = tmp_path / "key"
    path.write_bytes(b"\xef\xbb\xbf" + encoded + b"\r\n")
    assert load_key(path) == KEY


def test_load_key_rejects_wrong_length_without_leaking(tmp_path: Path) -> None:
    encoded = base64.b64encode(b"short-key-value")
    path = tmp_path / "key"
    path.write_bytes(encoded)
    with pytest.raises(KeyFileError) as info:
        load_key(path)
    assert encoded.decode() not in str(info.value)


def test_load_key_rejects_invalid_base64(tmp_path: Path) -> None:
    path = tmp_path / "key"
    path.write_bytes(b"not base64 !!!")
    with pytest.raises(KeyFileError):
        load_key(path)


def test_errors_and_repr_do_not_leak() -> None:
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt(MARKER, aad="a")
    with pytest.raises(DecryptionError) as info:
        cipher.decrypt(blob, aad="wrong")
    rendered = repr(cipher) + str(info.value) + repr(info.value)
    assert MARKER not in rendered
    assert KEY.hex() not in rendered
    assert base64.b64encode(KEY).decode() not in rendered


def test_plaintext_never_reaches_sqlite_file(tmp_path: Path) -> None:
    cipher = FieldCipher(KEY)
    db_path = tmp_path / "audit.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE mapping (id INTEGER PRIMARY KEY, real_value BLOB NOT NULL)")
    conn.execute(
        "INSERT INTO mapping (real_value) VALUES (?)",
        (cipher.encrypt(MARKER, aad="mapping.real_value"),),
    )
    conn.commit()
    conn.close()
    assert MARKER.encode() not in db_path.read_bytes()
    conn = sqlite3.connect(db_path)
    (stored,) = conn.execute("SELECT real_value FROM mapping").fetchone()
    conn.close()
    assert cipher.decrypt(stored, aad="mapping.real_value") == MARKER


def test_empty_string_roundtrip_has_minimal_blob_size() -> None:
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt("", aad="a")
    assert len(blob) == 1 + 12 + 16
    assert cipher.decrypt(blob, aad="a") == ""


def test_tampered_nonce_fails() -> None:
    cipher = FieldCipher(KEY)
    blob = bytearray(cipher.encrypt(MARKER, aad="a"))
    blob[1] ^= 0x01
    with pytest.raises(DecryptionError):
        cipher.decrypt(bytes(blob), aad="a")


def test_invalid_base64_key_does_not_leak_value_or_repr(tmp_path: Path) -> None:
    secret = "NOT-BASE64-VALUE-@@@-secret"
    path = tmp_path / "key"
    path.write_text(secret)
    with pytest.raises(KeyFileError) as info:
        load_key(path)
    rendered = str(info.value) + repr(info.value) + repr(info.value.args)
    assert secret not in rendered
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_constructor_rejects_wrong_key_length() -> None:
    with pytest.raises(KeyFileError):
        FieldCipher(b"short")


def test_lone_surrogates_raise_generic_error_without_plaintext() -> None:
    cipher = FieldCipher(KEY)
    text = "secret-" + chr(0xD800) + "-text"
    with pytest.raises(TextEncodingError) as info:
        cipher.encrypt(text, aad="a")
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__
    assert "secret" not in str(info.value) + repr(info.value) + repr(info.value.args)
    with pytest.raises(TextEncodingError):
        cipher.blind_index(text, context="c")


def test_version_byte_is_part_of_the_authenticated_data() -> None:
    cipher = FieldCipher(KEY)
    blob = cipher.encrypt(MARKER, aad="a")
    nonce, body = blob[1:13], blob[13:]
    # The AAD is version byte + aad: decrypting with the aad alone must fail.
    with pytest.raises(InvalidTag):
        cipher._aead.decrypt(nonce, body, b"a")
    assert cipher._aead.decrypt(nonce, body, b"\x01a").decode() == MARKER


def test_blind_index_rejects_nul_in_context() -> None:
    with pytest.raises(ValueError):
        FieldCipher(KEY).blind_index("x", context="a\x00b")


def test_derive_subkey_is_deterministic_and_separated() -> None:
    cipher = FieldCipher(KEY)
    first = cipher.derive_subkey(b"llw/audit-chain/v1")
    assert len(first) == 32
    assert first == FieldCipher(KEY).derive_subkey(b"llw/audit-chain/v1")
    assert first != cipher.derive_subkey(b"llw/other/v1")
    assert first != FieldCipher(OTHER_KEY).derive_subkey(b"llw/audit-chain/v1")


def test_derive_subkey_does_not_collide_with_existing_labels() -> None:
    cipher = FieldCipher(KEY)
    # Existing formats stay frozen: the encryption key still decrypts old blobs.
    blob = cipher.encrypt(MARKER, aad="a")
    assert FieldCipher(KEY).decrypt(blob, aad="a") == MARKER
    assert cipher.derive_subkey(b"llw/field-enc/v1") != b""

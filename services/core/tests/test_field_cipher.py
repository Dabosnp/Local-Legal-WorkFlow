import base64
import sqlite3
from pathlib import Path

import pytest

from storage.field_cipher import DecryptionError, FieldCipher, KeyFileError, load_key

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

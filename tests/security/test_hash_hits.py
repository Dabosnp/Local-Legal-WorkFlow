"""Unit tests of the hash-based secret matcher used by the INV-3 gates."""

import secrets

from _compose import hash_hits, sha256_hex


def _sentinel() -> str:
    # Contains `=` and spaces, like a base64 value with padding or a quoted passphrase.
    return f"{secrets.token_hex(6)}= {secrets.token_hex(6)} ={secrets.token_hex(4)}=="


def test_value_with_equals_and_spaces_is_found_as_whole_entry() -> None:
    value = _sentinel()
    hashes = {sha256_hex(value)}
    assert hash_hits(value, hashes)
    assert hash_hits(f"VAR={value}", hashes)  # value after the first `=`


def test_plain_token_is_found_inside_text() -> None:
    value = secrets.token_hex(12)
    assert hash_hits(f'prefix "{value}" suffix', {sha256_hex(value)})
    assert hash_hits(f"A={value}", {sha256_hex(value)})


def test_unrelated_text_is_not_a_hit() -> None:
    assert not hash_hits("A=b c", {sha256_hex(secrets.token_hex(12))})

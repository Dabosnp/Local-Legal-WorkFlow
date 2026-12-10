"""List of the practices enabled for the cloud (plan 010, step 8; D18, INV-8, INV-11)."""

from pathlib import Path

import pytest

from llw_core.cloud.allowlist import AllowlistError, CloudAllowlist, overlaps

MARKER = "MARKER-PII-0a1b2c3d"


def write(tmp_path: Path, text: str, encoding: str = "utf-8") -> Path:
    path = tmp_path / "pratiche.txt"
    path.write_bytes(text.encode(encoding))
    return path


def test_prefixes_one_per_line_without_comments_blanks_or_edge_slashes(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "\ufeff# pratiche abilitate\r\nRossi Mario\r\n\r\n  /Bianchi/2024/  \r\n"
        "# fine\r\nRossi Mario\r\n",
    )
    assert CloudAllowlist(path).load() == ("Rossi Mario", "Bianchi/2024")


def test_backslashes_become_slashes_and_names_are_nfc(tmp_path: Path) -> None:
    decomposed = "Caf\u0065\u0301 Verdi\\2024"
    assert CloudAllowlist(write(tmp_path, decomposed)).load() == ("Caf\u00e9 Verdi/2024",)


def test_an_unset_or_missing_file_is_an_empty_list(tmp_path: Path) -> None:
    assert CloudAllowlist(None).load() == ()
    assert CloudAllowlist(tmp_path / "manca.txt").load() == ()
    assert CloudAllowlist(write(tmp_path, "# solo commenti\n\n")).load() == ()


@pytest.mark.parametrize("kind", ["directory", "not-utf8", "too-many", "parent-segment"])
def test_an_unreadable_or_unsafe_file_is_an_error_without_names(tmp_path: Path, kind: str) -> None:
    if kind == "directory":
        path = tmp_path / "pratiche.txt"
        path.mkdir()
    elif kind == "not-utf8":
        path = write(tmp_path, f"Caf\u00e9 {MARKER}", encoding="latin-1")
    elif kind == "too-many":
        path = write(tmp_path, "\n".join(f"Cartella{n}" for n in range(201)))
    else:
        path = write(tmp_path, f"Rossi/../{MARKER}")
    with pytest.raises(AllowlistError) as info:
        CloudAllowlist(path).load()
    assert MARKER not in str(info.value) + repr(info.value)


def test_the_file_is_read_at_every_call(tmp_path: Path) -> None:
    path = write(tmp_path, "Rossi")
    allow = CloudAllowlist(path)
    assert allow.load() == ("Rossi",)
    write(tmp_path, "Rossi\nBianchi")
    assert allow.load() == ("Rossi", "Bianchi")


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        ("Rossi", True),  # a listed folder
        ("Rossi/2024", True),  # inside a listed folder
        ("Rossi 2", False),  # same start, other folder
        ("Verdi", False),
        ("Bianchi", True),  # a parent of a listed sub-folder: the query narrows to the listed part
        ("Bianchi/2023", False),
        ("Bianchi/2024/atti", True),
    ],
)
def test_a_practice_overlaps_when_one_contains_the_other(node: str, expected: bool) -> None:
    assert overlaps(node, ("Rossi", "Bianchi/2024")) is expected

from check_image_pins import find_violations

DIGEST = "a" * 64


def test_latest_is_rejected() -> None:
    assert find_violations("services:\n  a:\n    image: foo:latest\n")


def test_version_without_digest_is_rejected() -> None:
    assert find_violations("    image: foo:1.2\n")


def test_untagged_image_is_rejected() -> None:
    assert find_violations("    image: foo\n")


def test_digest_is_accepted() -> None:
    assert find_violations(f"    image: foo@sha256:{DIGEST}\n") == []


def test_version_and_digest_is_accepted() -> None:
    assert find_violations(f"    image: foo:1.2@sha256:{DIGEST}\n") == []


def test_short_digest_is_rejected() -> None:
    assert find_violations("    image: foo@sha256:abc123\n")


def test_latest_with_digest_is_rejected() -> None:
    assert find_violations(f"    image: foo:latest@sha256:{DIGEST}\n")


def test_violation_reports_line_number() -> None:
    result = find_violations("a: 1\nimage: foo:latest\n")
    assert result and result[0].startswith("line 2")


def test_no_image_lines() -> None:
    assert find_violations("services: {}\n") == []

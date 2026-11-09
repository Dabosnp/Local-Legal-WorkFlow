from pathlib import Path

from check_image_pins import (
    check_root,
    find_compose_violations,
    find_dockerfile_violations,
    find_violations,
)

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


def _svc(body: str) -> str:
    return f"services:\n  a:\n{body}"


def test_compose_build_without_image_is_accepted() -> None:
    assert find_compose_violations(_svc("    build: services/a\n")) == []


def test_compose_build_with_local_image_is_accepted() -> None:
    assert find_compose_violations(_svc("    build: .\n    image: llw-core:local\n")) == []


def test_compose_service_without_image_or_build_is_rejected() -> None:
    assert find_compose_violations(_svc("    restart: always\n"))


def test_compose_override_without_image_is_accepted() -> None:
    assert find_compose_violations(_svc("    restart: always\n"), override=True) == []


def test_compose_image_without_digest_is_rejected() -> None:
    assert find_compose_violations(_svc("    image: ghcr.io/x/y:1.0\n"))


def test_compose_latest_is_rejected() -> None:
    assert find_compose_violations(_svc("    image: ghcr.io/x/y:latest\n"))


def test_compose_digest_is_accepted() -> None:
    assert find_compose_violations(_svc(f"    image: ghcr.io/x/y:1.0@sha256:{DIGEST}\n")) == []


def test_yaml_extension_and_override_are_globbed(tmp_path: Path) -> None:
    (tmp_path / "compose.override.yaml").write_text(_svc("    image: foo:1\n"), encoding="utf-8")
    assert check_root(tmp_path)


def test_unparsable_yaml_falls_back_to_lines() -> None:
    assert find_compose_violations("image: foo:latest\n  bad: [\n")


def test_dockerfile_from_without_digest_is_rejected() -> None:
    assert find_dockerfile_violations("FROM python:3.12-slim\n")


def test_dockerfile_from_with_digest_is_accepted() -> None:
    assert find_dockerfile_violations(f"FROM python:3.12@sha256:{DIGEST} AS builder\n") == []


def test_dockerfile_internal_stage_is_accepted() -> None:
    text = f"FROM python:3.12@sha256:{DIGEST} AS builder\nFROM builder\nCOPY --from=builder /a /b\n"
    assert find_dockerfile_violations(text) == []


def test_dockerfile_copy_from_external_without_digest_is_rejected() -> None:
    text = (
        f"FROM python:3.12@sha256:{DIGEST}\nCOPY --from=ghcr.io/astral-sh/uv:0.12.19 /uv /bin/uv\n"
    )
    assert find_dockerfile_violations(text)


def test_dockerfile_in_services_is_checked(tmp_path: Path) -> None:
    (tmp_path / "services" / "a").mkdir(parents=True)
    (tmp_path / "services" / "a" / "Dockerfile").write_text("FROM python:3.12\n", encoding="utf-8")
    assert check_root(tmp_path)

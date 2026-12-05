"""Shared pytest setup for tests/security."""

import os
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
for _dir in (
    ROOT / "services" / "core",
    ROOT / "services" / "core" / "tests",
    ROOT / "services" / "anonymizer",
    ROOT / "eval" / "anonymization",
):
    if str(_dir) not in sys.path:
        sys.path.insert(0, str(_dir))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "docker: needs the running stack (LLW_RUNTIME_TESTS=1)"
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if os.environ.get("LLW_RUNTIME_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="stack non attivo")
    for item in items:
        if "docker" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def rendered(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Rendered compose config and the hashes of the sentinel secrets."""
    from _compose import render_compose

    return render_compose(ROOT, tmp_path_factory.mktemp("render"))

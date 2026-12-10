"""Integration tests need the running stack: skipped unless LLW_RUNTIME_TESTS=1."""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for _path in (
    ROOT / "tests" / "security",
    ROOT / "services" / "core",
    ROOT / "services" / "core" / "tests",
    ROOT / "eval" / "anonymization",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))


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

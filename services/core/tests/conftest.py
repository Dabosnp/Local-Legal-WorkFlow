import base64
import secrets
from pathlib import Path

import pytest

from llw_core.settings import Settings


@pytest.fixture(autouse=True)
def _local_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCAL_MODEL", "test-model:1b")


@pytest.fixture
def secrets_dir(tmp_path: Path) -> Path:
    (tmp_path / "litellm_master_key").write_text(secrets.token_hex(24), encoding="utf-8")
    (tmp_path / "core_internal_key").write_text(secrets.token_hex(32), encoding="utf-8")
    (tmp_path / "audit_db_key").write_text(
        base64.b64encode(secrets.token_bytes(32)).decode(), encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def settings(secrets_dir: Path) -> Settings:
    return Settings(  # type: ignore[call-arg]
        _secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key"
    )

import base64
import secrets
from collections.abc import Callable
from pathlib import Path

import pytest
from fakes import FakeOllama
from fastapi.testclient import TestClient

from llw_core.main import create_app
from llw_core.settings import Settings


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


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
        _secrets_dir=secrets_dir,
        audit_db_key_file=secrets_dir / "audit_db_key",
        core_db_path=secrets_dir / "llw.db",
    )


@pytest.fixture
def fake_ollama() -> FakeOllama:
    return FakeOllama()


@pytest.fixture
def make_client(settings: Settings) -> Callable[[FakeOllama], TestClient]:
    def build(fake: FakeOllama) -> TestClient:
        return TestClient(create_app(settings, fake.factory))

    return build


@pytest.fixture
def auth_headers(settings: Settings) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.core_internal_key.get_secret_value()}",
        "X-OpenWebUI-User-Id": "u-test",
    }

import secrets
from pathlib import Path

import pytest
from pydantic import ValidationError

from llw_core.settings import Settings


def test_valid_settings(settings: Settings) -> None:
    assert len(settings.litellm_master_key.get_secret_value()) >= 32
    assert settings.litellm_url == "http://litellm:4000"


def test_extra_files_in_secrets_dir_are_tolerated(secrets_dir: Path) -> None:
    (secrets_dir / "unrelated").write_text("x", encoding="utf-8")
    Settings(_secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key")  # type: ignore[call-arg]


@pytest.mark.parametrize("name", ["litellm_master_key", "core_internal_key"])
def test_missing_secret_fails(secrets_dir: Path, name: str) -> None:
    (secrets_dir / name).unlink()
    with pytest.raises(ValidationError):
        Settings(_secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key")  # type: ignore[call-arg]


def test_empty_secret_fails(secrets_dir: Path) -> None:
    (secrets_dir / "core_internal_key").write_text("", encoding="utf-8")
    with pytest.raises(ValidationError):
        Settings(_secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key")  # type: ignore[call-arg]


def test_short_secret_fails(secrets_dir: Path) -> None:
    (secrets_dir / "core_internal_key").write_text("short", encoding="utf-8")
    with pytest.raises(ValidationError):
        Settings(_secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key")  # type: ignore[call-arg]


def test_bad_audit_key_fails_without_value(secrets_dir: Path) -> None:
    bad = secrets.token_hex(8) + "!!notbase64"
    (secrets_dir / "audit_db_key").write_text(bad, encoding="utf-8")
    with pytest.raises(ValidationError) as info:
        Settings(_secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key")  # type: ignore[call-arg]
    shown = str(info.value.errors(include_input=False, include_url=False, include_context=False))
    if bad in shown:
        pytest.fail("secret value leaked in validation errors")


def test_load_settings_exits_without_leaking(
    secrets_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from llw_core import settings as mod

    value = secrets.token_hex(15)  # 30 chars: below the minimum of 32
    (secrets_dir / "core_internal_key").write_text(value, encoding="utf-8")
    monkeypatch.setitem(Settings.model_config, "secrets_dir", str(secrets_dir))
    monkeypatch.setenv("AUDIT_DB_KEY_FILE", str(secrets_dir / "audit_db_key"))
    with pytest.raises(SystemExit) as info:
        mod.load_settings()
    assert info.value.code == 1
    out = capsys.readouterr()
    if value in out.out + out.err:
        pytest.fail("secret value leaked in output")


def test_local_model_is_required(secrets_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOCAL_MODEL", raising=False)
    with pytest.raises(ValidationError) as info:
        Settings(_secrets_dir=secrets_dir, audit_db_key_file=secrets_dir / "audit_db_key")  # type: ignore[call-arg]
    assert [e["loc"] for e in info.value.errors(include_input=False)] == [("local_model",)]


def test_local_model_defaults(settings: Settings) -> None:
    assert settings.local_model == "test-model:1b"
    assert settings.ollama_connect_timeout_s == 5.0
    assert settings.ollama_read_timeout_s == 300.0
    assert settings.ollama_think is False

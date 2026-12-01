"""Settings from the environment: defaults, validation, no switch that disables the model."""

import dataclasses

import pytest

from llw_anonymizer.main import create_app
from llw_anonymizer.settings import Settings, SettingsError


def test_defaults() -> None:
    settings = Settings.from_env({})
    assert settings == Settings(
        model_dir="/app/model",
        num_threads=12,
        analyze_timeout_s=20.0,
        max_chars=60_000,
        concurrency=1,
    )


def test_values_from_the_environment() -> None:
    env = {
        "ANON_MODEL_DIR": "/tmp/m",
        "ANON_NUM_THREADS": "8",
        "ANON_ANALYZE_TIMEOUT_S": "12.5",
        "ANON_MAX_CHARS": "5000",
        "ANON_CONCURRENCY": "2",
    }
    assert Settings.from_env(env) == Settings("/tmp/m", 8, 12.5, 5000, 2)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ANON_NUM_THREADS", "zero"),
        ("ANON_NUM_THREADS", "0"),
        ("ANON_NUM_THREADS", "65"),
        ("ANON_ANALYZE_TIMEOUT_S", "nan"),
        ("ANON_ANALYZE_TIMEOUT_S", "0.5"),
        ("ANON_MAX_CHARS", "-1"),
        ("ANON_CONCURRENCY", "9"),
    ],
)
def test_invalid_values_stop_the_service(name: str, value: str) -> None:
    with pytest.raises(SettingsError) as info:
        Settings.from_env({name: value})
    assert name in str(info.value) and value not in str(info.value).replace(name, "")


def test_invalid_environment_prevents_app_creation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANON_MAX_CHARS", "abc")
    with pytest.raises(SettingsError):
        create_app()


def test_no_field_can_disable_the_model() -> None:
    names = {f.name for f in dataclasses.fields(Settings)}
    assert names == {"model_dir", "num_threads", "analyze_timeout_s", "max_chars", "concurrency"}


def test_threads_are_clamped_to_the_available_processors(monkeypatch: pytest.MonkeyPatch) -> None:
    from llw_anonymizer.ner import hf_backend

    monkeypatch.setattr(hf_backend.os, "cpu_count", lambda: 4)
    assert hf_backend.effective_threads(12) == 4
    assert hf_backend.effective_threads(2) == 2
    monkeypatch.setattr(hf_backend.os, "cpu_count", lambda: None)
    assert hf_backend.effective_threads(12) == 12

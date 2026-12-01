"""Settings of the anonymizer from the environment (stdlib only, validated at startup).

An invalid value stops the service (``SettingsError``): it never starts with a guessed value.
There is deliberately no variable that disables the model or enables a rules-only mode (INV-1).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


class SettingsError(Exception):
    """Invalid configuration. The message names the variable, never its value."""


@dataclass(frozen=True)
class Settings:
    model_dir: str = "/app/model"
    num_threads: int = 12
    analyze_timeout_s: float = 20.0
    max_chars: int = 60_000
    concurrency: int = 1

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source = os.environ if env is None else env
        defaults = cls()
        return cls(
            model_dir=_text(source, "ANON_MODEL_DIR", defaults.model_dir),
            num_threads=_integer(source, "ANON_NUM_THREADS", defaults.num_threads, 1, 64),
            analyze_timeout_s=_number(
                source, "ANON_ANALYZE_TIMEOUT_S", defaults.analyze_timeout_s, 1.0, 600.0
            ),
            max_chars=_integer(source, "ANON_MAX_CHARS", defaults.max_chars, 100, 1_000_000),
            concurrency=_integer(source, "ANON_CONCURRENCY", defaults.concurrency, 1, 8),
        )


def _raw(source: Mapping[str, str], name: str) -> str | None:
    value = source.get(name)
    if value is None or value.strip() == "":
        return None
    return value.strip()


def _text(source: Mapping[str, str], name: str, default: str) -> str:
    return _raw(source, name) or default


def _integer(source: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = _raw(source, name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SettingsError(f"valore non valido: {name}") from None
    if not low <= value <= high:
        raise SettingsError(f"valore fuori intervallo: {name}")
    return value


def _number(source: Mapping[str, str], name: str, default: float, low: float, high: float) -> float:
    raw = _raw(source, name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise SettingsError(f"valore non valido: {name}") from None
    if not low <= value <= high:
        raise SettingsError(f"valore fuori intervallo: {name}")
    return value

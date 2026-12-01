"""Fail-fast settings (secrets come from /run/secrets, ADR 002/003)."""

import logging
import sys
from pathlib import Path

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from storage.field_cipher import KeyFileError, load_key

MIN_KEY_LEN = 32
_log = logging.getLogger("llw_core.settings")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(secrets_dir="/run/secrets", extra="forbid")

    litellm_master_key: SecretStr = Field(min_length=MIN_KEY_LEN)
    core_internal_key: SecretStr = Field(min_length=MIN_KEY_LEN)
    audit_db_key_file: Path = Field(
        default=Path("/run/secrets/audit_db_key"), validate_default=True
    )
    core_db_path: Path = Path("/data/core/llw.db")
    anonymizer_url: str = "http://anonymizer:8000"
    ollama_url: str = "http://ollama:11434"
    litellm_url: str = "http://litellm:4000"
    ready_timeout_s: float = 2.0
    # Greater than the 20 s analysis limit of the anonymizer (plan 007, step 6).
    anon_timeout_s: float = 25.0
    # Required (TRD 5): without it the service does not start. Read from LOCAL_MODEL.
    local_model: str = Field(min_length=1)
    ollama_connect_timeout_s: float = 5.0
    # Max wait between two chunks (the whole answer when not streaming). To be tuned on CPU.
    ollama_read_timeout_s: float = 300.0
    # Reasoning of qwen3 on CPU adds a lot of latency; message.thinking is never forwarded.
    ollama_think: bool = False

    @field_validator("audit_db_key_file")
    @classmethod
    def _check_audit_key(cls, value: Path) -> Path:
        try:
            load_key(value)
        except (OSError, KeyFileError):
            raise ValueError("audit db key file is missing or malformed") from None
        return value


def load_settings() -> Settings:
    """Build settings or exit(1) logging only field names and error types."""
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        for err in exc.errors(include_input=False, include_url=False, include_context=False):
            _log.error(
                "settings_invalid",
                extra={"check": ".".join(str(p) for p in err["loc"]), "error_type": err["type"]},
            )
        sys.exit(1)

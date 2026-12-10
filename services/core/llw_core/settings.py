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

    # Cloud flow (plan 007). The alias is the stable LiteLLM model_name (D20); `cloud_model`
    # is the real model, recorded in the audit log (env CLOUD_MODEL).
    cloud_model_alias: str = "studio-cloud"
    cloud_model: str = "claude-sonnet-5-5"
    cloud_provider: str = "anthropic"
    cloud_max_tokens: int = Field(default=4096, ge=1)
    cloud_timeout_s: float = 120.0
    # D3: legend placeholder -> real value in the preview (shown only inside webui).
    preview_legend: bool = True
    draft_ttl_s: float = Field(default=86400.0, gt=0)
    draft_payload_retention_s: float = 7 * 86400.0
    # Plan 010 (D18): text file with the practices enabled for the cloud archive, mounted read-only
    # and outside the repository (env CLOUD_ARCHIVE_ALLOWLIST_FILE). Unset or empty: disabled.
    cloud_archive_allowlist_file: Path | None = None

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

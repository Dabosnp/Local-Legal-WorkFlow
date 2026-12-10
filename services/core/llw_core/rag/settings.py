"""RAG settings (plan 008, step 4). No secrets: the worker never reads /run/secrets."""

import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_log = logging.getLogger("llw_core.rag.settings")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_TAG = re.compile(r"^[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+$")


class RagSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="forbid")

    archive_root: Path = Path("/archive")
    index_dir: Path = Path("/data/rag-index")
    archive_path_pattern: str = "{cliente}/{fascicolo}/**"
    archive_scan_interval_s: int = Field(default=60, ge=1)
    stability_window_s: int = Field(default=30, ge=0)
    embed_model: str = "bge-m3:567m"
    embed_model_digest: str = ""
    models_lock_path: Path = Path("/app/models.lock.json")
    embed_batch_size: int = Field(default=16, ge=1, le=256)
    rag_num_threads: int = Field(default=4, ge=1, le=64)
    max_file_mb: int = Field(default=100, ge=1)
    max_pages: int = Field(default=2000, ge=1)
    doc_timeout_s: int = Field(default=900, ge=1)
    low_text_chars_per_page: int = Field(default=200, ge=1)
    chunk_max_tokens: int = Field(default=512, ge=100, le=2000)
    table_structure: bool = False
    # Docling layout model and bge-m3 tokenizer (included in the image, DOCLING_ARTIFACTS_PATH).
    docling_artifacts_path: Path = Path("/app/models")
    ocr_enabled: bool = True
    ollama_url: str = "http://ollama:11434"
    # Retrieval (plan 009, D1-D4). The relevance threshold is provisional: tuned on the dev
    # gold set at step 15 of the plan.
    top_k: int = Field(default=6, ge=1, le=20)
    retrieval_candidates: int = Field(default=6, ge=1, le=200)
    rrf_k: int = Field(default=60, ge=1)
    relevance_min_similarity: float = Field(
        default=0.54, ge=0.0, le=1.0,
        validation_alias=AliasChoices("RELEVANCE_THRESHOLD", "relevance_min_similarity"),
    )  # fmt: skip
    # Plan 010 (ADR 014, D10): relevance no longer depends on the size of the archive. A result is
    # relevant when the terms of the question covered by a candidate passage reach this fraction,
    # or the dense similarity reaches RELEVANCE_THRESHOLD, or a file name matches. Provisional:
    # tuned on the synthetic gold set (step 11) and on the private one (step 15).
    relevance_min_coverage: float = Field(default=0.6, ge=0.0, le=1.0)
    # The absolute BM25 floor of plan 009 is gone (it scaled with the archive, T-38): the value is
    # still accepted so existing .env files keep working, and ignored (``warn_deprecated``).
    text_min_score: float = Field(
        default=7.0, ge=0.0, le=1000.0,
        validation_alias=AliasChoices("RELEVANCE_TEXT_MIN_SCORE", "text_min_score"),
    )  # fmt: skip
    practice_catalog_ttl_s: float = Field(default=60.0, ge=0.0, le=86_400.0)
    practice_max_nodes: int = Field(default=20_000, ge=1, le=1_000_000)
    context_max_chars: int = Field(default=12_000, ge=1_000, le=100_000)
    query_max_chars: int = Field(default=2_000, ge=1, le=20_000)
    rerank_enabled: bool = False
    query_embed_timeout_s: float = Field(default=10.0, gt=0, le=120)

    @field_validator("embed_model")
    @classmethod
    def _pinned_tag(cls, value: str) -> str:
        # D9 (INV-6): an explicit tag is required, `latest` and a bare name are rejected.
        if not _TAG.match(value) or value.endswith(":latest"):
            raise ValueError("embed model must carry an explicit tag")
        return value

    @field_validator("embed_model_digest")
    @classmethod
    def _digest_format(cls, value: str) -> str:
        if value and not _DIGEST.match(value):
            raise ValueError("digest must be sha256:<64 hex>")
        return value

    @field_validator("rerank_enabled")
    @classmethod
    def _no_reranker_yet(cls, value: bool) -> bool:
        # ADR 013 (D2): no reranker model in this phase; enabling it is a configuration error.
        if value:
            raise ValueError("no reranker is available")
        return value

    @model_validator(mode="after")
    def _candidates_cover_top_k(self) -> "RagSettings":
        if self.retrieval_candidates < self.top_k:
            raise ValueError("retrieval_candidates must be at least top_k")
        return self

    @model_validator(mode="after")
    def _digest_from_lock(self) -> "RagSettings":
        if not self.embed_model_digest:
            self.embed_model_digest = _digest_from_lock(self.models_lock_path, self.embed_model)
        return self


def _digest_from_lock(path: Path, model: str) -> str:
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        digest = str(data["models"][model]["digest"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return digest if _DIGEST.match(digest) else ""


def warn_deprecated(settings: RagSettings) -> None:
    """One event per ignored setting that was set explicitly: the name only, never the value."""
    if "text_min_score" in settings.model_fields_set:
        _log.warning("rag_setting_deprecated", extra={"check": "RELEVANCE_TEXT_MIN_SCORE"})


def load_rag_settings() -> RagSettings:
    """Build the settings or exit(1) logging only field names and error types."""
    try:
        settings = RagSettings()
        warn_deprecated(settings)
        return settings
    except ValidationError as exc:
        for err in exc.errors(include_input=False, include_url=False, include_context=False):
            _log.error(
                "rag_settings_invalid",
                extra={"check": ".".join(str(p) for p in err["loc"]), "error_type": err["type"]},
            )
        sys.exit(1)

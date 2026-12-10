"""RagSettings (plan 008, step 4): defaults, validation, no secrets."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from llw_core.rag.settings import RagSettings, load_rag_settings, warn_deprecated

SECRET_FIELDS = ("secret", "password", "api_key", "_key", "auth_token")


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    # Other tests point DOCLING_ARTIFACTS_PATH at the host cache for the whole session.
    monkeypatch.delenv("DOCLING_ARTIFACTS_PATH", raising=False)
    s = RagSettings()
    assert s.archive_root == Path("/archive")
    assert s.index_dir == Path("/data/rag-index")
    assert s.archive_path_pattern == "{cliente}/{fascicolo}/**"
    assert s.archive_scan_interval_s == 60
    assert s.stability_window_s == 30
    assert s.embed_model == "bge-m3:567m"
    assert s.max_file_mb == 100
    assert s.max_pages == 2000
    assert s.doc_timeout_s == 900
    assert s.chunk_max_tokens == 512
    assert s.table_structure is False
    assert s.rag_num_threads == 4
    assert s.docling_artifacts_path == Path("/app/models") and s.ocr_enabled is True


def test_no_secret_fields_and_extra_forbidden() -> None:
    for name in RagSettings.model_fields:
        assert not any(word in name for word in SECRET_FIELDS)
    assert RagSettings.model_config.get("extra") == "forbid"
    assert not RagSettings.model_config.get("secrets_dir")


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARCHIVE_SCAN_INTERVAL_S", "120")
    monkeypatch.setenv("RAG_NUM_THREADS", "2")
    monkeypatch.setenv("EMBED_MODEL", "bge-m3:567m")
    s = RagSettings()
    assert (s.archive_scan_interval_s, s.rag_num_threads) == (120, 2)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ARCHIVE_SCAN_INTERVAL_S", "0"),
        ("RAG_NUM_THREADS", "-1"),
        ("CHUNK_MAX_TOKENS", "50"),
        ("MAX_FILE_MB", "0"),
        ("EMBED_BATCH_SIZE", "0"),
        ("EMBED_MODEL", ""),
        ("EMBED_MODEL", "bge-m3"),
        ("EMBED_MODEL", "bge-m3:latest"),
    ],
)
def test_invalid_values_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        RagSettings()


def test_invalid_values_exit_with_field_names_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("RAG_NUM_THREADS", "MARKER-PII-3f2a")
    with pytest.raises(SystemExit) as exc:
        load_rag_settings()
    assert exc.value.code == 1
    text = " ".join(
        f"{r.getMessage()} {getattr(r, 'check', '')} {getattr(r, 'error_type', '')}"
        for r in caplog.records
    )
    if "MARKER-PII-3f2a" in text:
        pytest.fail("value echoed in the log")
    assert "rag_num_threads" in text


def test_digest_comes_from_lock_file(tmp_path: Path) -> None:
    digest = "sha256:" + "ab" * 32
    lock = tmp_path / "models.lock.json"
    lock.write_text(
        json.dumps({"models": {"bge-m3:567m": {"digest": digest, "license": "MIT"}}}),
        encoding="utf-8",
    )
    assert RagSettings(models_lock_path=lock).embed_model_digest == digest
    assert RagSettings(models_lock_path=tmp_path / "missing.json").embed_model_digest == ""


def test_digest_format_checked() -> None:
    with pytest.raises(ValidationError):
        RagSettings(embed_model_digest="sha256:short")


# retrieval settings (plan 009, step 5; D1-D4, D2) ------------------------------------------------

ROOT = Path(__file__).resolve().parents[3]


def test_retrieval_defaults() -> None:
    s = RagSettings()
    assert s.top_k == 6 and s.retrieval_candidates == 6 and s.rrf_k == 60
    assert s.relevance_min_similarity == pytest.approx(0.54) and s.text_min_score == 7.0
    assert s.context_max_chars == 12_000 and s.query_max_chars == 2_000
    assert s.rerank_enabled is False and s.query_embed_timeout_s > 0


def test_retrieval_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOP_K", "8")
    monkeypatch.setenv("RETRIEVAL_CANDIDATES", "20")
    monkeypatch.setenv("RELEVANCE_TEXT_MIN_SCORE", "3.5")
    monkeypatch.setenv("RELEVANCE_THRESHOLD", "0.61")
    monkeypatch.setenv("RERANK_ENABLED", "false")
    s = RagSettings()
    assert s.top_k == 8 and s.relevance_min_similarity == pytest.approx(0.61)
    assert s.retrieval_candidates == 20 and s.text_min_score == 3.5


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("TOP_K", "0"), ("TOP_K", "21"), ("TOP_K", "x"),
        ("RETRIEVAL_CANDIDATES", "5"),  # below TOP_K (6)
        ("RRF_K", "0"), ("RELEVANCE_THRESHOLD", "1.5"), ("RELEVANCE_THRESHOLD", "-0.1"),
        ("CONTEXT_MAX_CHARS", "100"), ("QUERY_MAX_CHARS", "0"),
        ("QUERY_EMBED_TIMEOUT_S", "0"),
    ],
)  # fmt: skip
def test_retrieval_invalid_values_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        RagSettings()


@pytest.mark.parametrize("value", ["1", "true", "True", "yes"])
def test_rerank_enabled_is_refused_until_a_reranker_exists(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("RERANK_ENABLED", value)
    with pytest.raises(ValidationError):
        RagSettings()


def test_compose_passes_only_variables_for_the_retrieval() -> None:
    compose = (ROOT / "compose.yml").read_text(encoding="utf-8")
    assert "TOP_K: ${TOP_K:-6}" in compose
    assert "RELEVANCE_THRESHOLD: ${RELEVANCE_THRESHOLD:-" in compose
    assert "RERANK_ENABLED: ${RERANK_ENABLED:-false}" in compose


def test_env_example_documents_the_retrieval_variables() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name in ("TOP_K", "RELEVANCE_THRESHOLD", "RERANK_ENABLED"):
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{name}="))
        assert lines[index - 1].startswith("#"), name  # commented
        assert "DA DEFINIRE" not in lines[index - 1], name
        assert lines[index].split("=", 1)[1].strip() != "", name  # has a value
    assert "RERANK_ENABLED=0" in lines


# plan 010, step 6 (D10): size-independent relevance ---------------------------------------------


def test_practice_and_relevance_defaults() -> None:
    s = RagSettings()
    assert s.relevance_min_coverage == pytest.approx(0.6)
    assert s.practice_catalog_ttl_s == 60 and s.practice_max_nodes == 20_000


def test_practice_and_relevance_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RELEVANCE_MIN_COVERAGE", "0.75")
    monkeypatch.setenv("PRACTICE_CATALOG_TTL_S", "5")
    monkeypatch.setenv("PRACTICE_MAX_NODES", "100")
    s = RagSettings()
    assert s.relevance_min_coverage == pytest.approx(0.75)
    assert s.practice_catalog_ttl_s == 5 and s.practice_max_nodes == 100


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RELEVANCE_MIN_COVERAGE", "1.1"), ("RELEVANCE_MIN_COVERAGE", "-0.1"),
        ("PRACTICE_CATALOG_TTL_S", "-1"), ("PRACTICE_MAX_NODES", "0"),
    ],
)  # fmt: skip
def test_practice_and_relevance_invalid_values_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        RagSettings()


def test_the_absolute_bm25_floor_is_accepted_but_ignored_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("RELEVANCE_TEXT_MIN_SCORE", "3.5")
    s = RagSettings()
    with caplog.at_level("WARNING", logger="llw_core.rag.settings"):
        warn_deprecated(s)
    events = [r for r in caplog.records if r.msg == "rag_setting_deprecated"]
    assert len(events) == 1 and events[0].__dict__["check"] == "RELEVANCE_TEXT_MIN_SCORE"
    caplog.clear()
    monkeypatch.delenv("RELEVANCE_TEXT_MIN_SCORE")
    with caplog.at_level("WARNING", logger="llw_core.rag.settings"):
        warn_deprecated(RagSettings())
    assert not caplog.records  # not set: nothing to warn about


def test_compose_and_env_example_carry_the_new_variables_and_not_the_old_floor() -> None:
    compose = (ROOT / "compose.yml").read_text(encoding="utf-8")
    assert "RELEVANCE_MIN_COVERAGE: ${RELEVANCE_MIN_COVERAGE:-0.6}" in compose
    assert "PRACTICE_CATALOG_TTL_S: ${PRACTICE_CATALOG_TTL_S:-60}" in compose
    assert "PRACTICE_MAX_NODES: ${PRACTICE_MAX_NODES:-20000}" in compose
    assert "RELEVANCE_TEXT_MIN_SCORE" not in compose
    example = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name in ("RELEVANCE_MIN_COVERAGE", "PRACTICE_CATALOG_TTL_S", "PRACTICE_MAX_NODES"):
        index = next(i for i, line in enumerate(example) if line.startswith(f"{name}="))
        assert example[index - 1].startswith("#"), name

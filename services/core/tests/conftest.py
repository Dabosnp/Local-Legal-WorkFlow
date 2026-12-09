import base64
import secrets
from collections.abc import Callable, Iterator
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


# --- RAG fixtures (plan 008): synthetic corpus and Docling models, built once per session ------

REPO = Path(__file__).resolve().parents[3]
RAG_EVAL = REPO / "eval" / "rag"
for _extra in (RAG_EVAL, REPO / "eval" / "anonymization"):
    if str(_extra) not in __import__("sys").path:
        __import__("sys").path.insert(0, str(_extra))


@pytest.fixture(scope="session")
def rag_corpus() -> Path:
    """The synthetic archive in .cache (generated when missing or different from the manifest)."""
    import hashlib
    import json

    from llw_eval_rag import generator

    target = REPO / ".cache" / "llw-rag-eval" / "corpus"
    manifest = json.loads((RAG_EVAL / "corpus.manifest.json").read_text(encoding="utf-8"))
    ok = all(
        (target / e["path"]).is_file()
        and hashlib.sha256((target / e["path"]).read_bytes()).hexdigest() == e["sha256"]
        for e in manifest["files"]
    )
    if not ok:
        for rel, data in generator.build_corpus().files.items():
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            (target / rel).write_bytes(data)
    return target


@pytest.fixture(scope="session")
def docling_models() -> Iterator[Path]:
    """Docling layout model and tokenizer files from docling.lock.json (verified, offline)."""
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "fetch_docling_models.py"
    spec = importlib.util.spec_from_file_location("fetch_docling_models", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dest = REPO / ".cache" / "llw-docling-models"
    assert module.main(["--dest", str(dest)]) == 0
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("DOCLING_ARTIFACTS_PATH", str(dest))
        patch.setenv("HF_HUB_OFFLINE", "1")
        patch.setenv("TRANSFORMERS_OFFLINE", "1")
        yield dest

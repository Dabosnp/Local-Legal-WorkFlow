"""The cloud smoke-test override (plan 007, D13) is test-only and removes litellm's egress.

Static: no production file cites it; the rendered override gives litellm the `llm` network only,
mounts the mock config and uses a synthetic key file outside `secrets/`.
"""

import json
import secrets
import subprocess
from pathlib import Path
from typing import Any

import pytest
from _compose import ROOT, compose_files, load_raw

OVERRIDE = ROOT / "tests" / "integration" / "compose.test-cloud.yml"
TEST_CONFIG = ROOT / "config" / "litellm" / "config.test.yaml"


def _render(tmp_path: Path) -> tuple[dict[str, Any], Path]:
    key = tmp_path / "synthetic_key"
    key.write_text("synthetic-" + secrets.token_hex(16), encoding="utf-8")
    env = tmp_path / "render.env"
    env.write_text(
        f"LLW_TEST_ANTHROPIC_KEY_FILE={key.as_posix()}\nCLOUD_MODEL=claude-sonnet-5-5\n"
        "ARCHIVE_PATH=./archive-default\nBIND_ADDRESS=127.0.0.1\n",
        encoding="utf-8",
    )
    cmd = [
        "docker",
        "compose",
        "--project-directory",
        str(ROOT),
        "--env-file",
        str(env),
        "-f",
        str(ROOT / "compose.yml"),
        "-f",
        str(OVERRIDE),
        "config",
        "--format",
        "json",
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, timeout=60, check=False
    )
    if result.returncode != 0:
        pytest.fail("docker compose config con l'override non riuscito")
    config: dict[str, Any] = json.loads(result.stdout)
    return config, key


def test_production_files_never_cite_the_override() -> None:
    for path in compose_files():
        text = path.read_text(encoding="utf-8")
        assert "config.test.yaml" not in text and "compose.test-cloud" not in text
    for name in ("run.ps1",):
        assert "compose.test-cloud" not in (ROOT / name).read_text(encoding="utf-8")
    assert OVERRIDE not in compose_files()


def test_override_removes_egress_and_uses_a_synthetic_key(tmp_path: Path) -> None:
    config, key = _render(tmp_path)
    litellm = config["services"]["litellm"]
    assert set(litellm["networks"]) == {"llm"}
    mounts = [
        v for v in litellm["volumes"] if v["target"] == "/etc/litellm/config.yaml"
    ]
    assert len(mounts) == 1 and mounts[0]["source"].endswith("config.test.yaml")
    secret_file = Path(config["secrets"]["anthropic_api_key"]["file"])
    assert secret_file == key
    assert ROOT not in secret_file.parents
    # every other service keeps its networks
    for name, service in config["services"].items():
        if name != "litellm":
            assert "egress" not in service.get("networks", {}) or name == "webui"


def test_mock_config_answers_without_a_provider() -> None:
    cfg = load_raw(TEST_CONFIG)
    params = cfg["model_list"][0]["litellm_params"]
    assert cfg["model_list"][0]["model_name"] == "studio-cloud"
    assert isinstance(params["mock_response"], str) and params["mock_response"]
    assert cfg["litellm_settings"]["turn_off_message_logging"] is True
    assert params["api_key"].startswith("os.environ/")

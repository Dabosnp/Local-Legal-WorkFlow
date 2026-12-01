"""LiteLLM: config file and fail-closed wrapper (ADR 002, INV-3).

The runtime test needs only the litellm image (not the stack): it runs the rendered wrapper
with `exec litellm ...` replaced by `exec true`, with synthetic secrets in a temp folder.
"""

import os
import secrets
import subprocess
from pathlib import Path
from typing import Any

import pytest
from _compose import ROOT, docker, load_raw

Rendered = tuple[dict[str, Any], dict[str, str]]


def _script(config: dict[str, Any]) -> str:
    entrypoint = config["services"]["litellm"]["entrypoint"]
    assert entrypoint[:2] == ["/bin/sh", "-c"]
    # `compose config` keeps the compose escape `$$`; the container sees a single `$`.
    return str(entrypoint[2]).replace("$$", "$")


def test_wrapper_is_fail_closed(rendered: Rendered) -> None:
    script = _script(rendered[0])
    assert script.startswith("set -eu;")
    assert 'k="$(cat /run/secrets/anthropic_api_key)"' in script
    assert 'm="$(cat /run/secrets/litellm_master_key)"' in script
    check = '[ -n "$k" ] && [ -n "$m" ] || exit 1'
    assert check in script
    assert script.index(check) < script.index("exec litellm")
    assert 'export ANTHROPIC_API_KEY="$k" LITELLM_MASTER_KEY="$m"' in script
    for line in script.split(";"):
        if "export" in line and "$(" in line:
            pytest.fail("export con command substitution nella stessa istruzione")


def test_litellm_config_file() -> None:
    cfg = load_raw(ROOT / "config" / "litellm" / "config.yaml")
    assert cfg["litellm_settings"]["turn_off_message_logging"] is True
    params = cfg["model_list"][0]["litellm_params"]
    assert params["api_key"].startswith("os.environ/")
    assert cfg["general_settings"]["master_key"].startswith("os.environ/")
    assert "callbacks" not in cfg["litellm_settings"]


def test_litellm_alias_and_no_retries() -> None:
    # Plan 007 (D15, D20): stable alias for the core, no automatic retry anywhere.
    cfg = load_raw(ROOT / "config" / "litellm" / "config.yaml")
    assert cfg["model_list"][0]["model_name"] == "studio-cloud"
    assert cfg["litellm_settings"]["num_retries"] == 0
    assert cfg["router_settings"]["num_retries"] == 0
    assert cfg["model_list"][0]["litellm_params"]["num_retries"] == 0
    assert "mock_response" not in cfg["model_list"][0]["litellm_params"]


def test_litellm_environment(rendered: Rendered) -> None:
    env = rendered[0]["services"]["litellm"]["environment"]
    assert "LITELLM_TELEMETRY_DISABLED" in env
    assert "LITELLM_LOCAL_MODEL_COST_MAP" in env


def _run_wrapper(
    image: str, script: str, tmp: Path, anthropic: str | None, master: str | None
) -> int:
    cmd = ["docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL"]
    for name, content in (("anthropic_api_key", anthropic), ("litellm_master_key", master)):
        if content is None:
            continue
        path = tmp / name
        path.write_text(content, encoding="utf-8")
        cmd += ["--mount", f"type=bind,source={path},target=/run/secrets/{name},readonly"]
    cmd += ["--entrypoint", "/bin/sh", image, "-c", script]
    env = {**os.environ, "MSYS_NO_PATHCONV": "1"}
    return subprocess.run(cmd, capture_output=True, timeout=120, check=False, env=env).returncode


@pytest.mark.docker
def test_wrapper_runtime_three_cases(rendered: Rendered, tmp_path: Path) -> None:
    config = rendered[0]
    image = config["services"]["litellm"]["image"]
    script = _script(config).replace(
        "exec litellm --config /etc/litellm/config.yaml --port 4000", "exec true"
    )
    assert "exec true" in script
    assert docker("image", "inspect", image).returncode == 0, "immagine litellm non presente"
    fake = "fake-" + secrets.token_hex(12)
    for case in ("a", "b", "c"):
        (tmp_path / case).mkdir()
    # (a) empty anthropic key
    assert _run_wrapper(image, script, tmp_path / "a", "", fake) != 0
    # (b) master key missing
    assert _run_wrapper(image, script, tmp_path / "b", fake, None) != 0
    # (c) positive control: both present
    assert _run_wrapper(image, script, tmp_path / "c", fake, fake + "x") == 0

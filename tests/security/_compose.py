"""Helpers to render the compose files for the static security gates (INV-2, INV-3).

The rendering never loads the real `.env`: an env-file in a temporary folder carries random
sentinel values for the secrets, so that any interpolation or pass-through shows up in the
rendered config. Only SHA-256 hashes of the sentinels are returned. The output of
`docker compose config` is never printed.
"""

import hashlib
import json
import secrets
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SENTINEL_VARS = ("ANTHROPIC_API_KEY", "LITELLM_MASTER_KEY")
DEFAULT_ENV = {
    "BIND_ADDRESS": "127.0.0.1",
    "CLOUD_MODEL": "claude-sonnet-5-5",
    "ARCHIVE_PATH": "./archive-default",
    "LOCAL_MODEL": "qwen3:1.7b",
    "EMBED_MODEL": "bge-m3",
    "OLLAMA_MAX_LOADED_MODELS": "2",
    "OLLAMA_KEEP_ALIVE": "5m",
}


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def compose_files(root: Path = ROOT) -> list[Path]:
    """All compose*.yml / compose*.yaml files, with compose.yml first."""
    files = sorted([*root.glob("compose*.yml"), *root.glob("compose*.yaml")])
    base = [f for f in files if f.name == "compose.yml"]
    return base + [f for f in files if f.name != "compose.yml"]


def render_compose(root: Path, tmp_dir: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """Render all compose files; return (config, {var name: sha256 of its sentinel})."""
    sentinels = {name: secrets.token_hex(24) for name in SENTINEL_VARS}
    env_file = tmp_dir / "render.env"
    lines = [f"{k}={v}" for k, v in {**DEFAULT_ENV, **sentinels}.items()]
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    files = compose_files(root)
    cmd = ["docker", "compose", "--project-directory", str(root), "--env-file", str(env_file)]
    for f in files:
        cmd += ["-f", str(f)]
    cmd += ["config", "--format", "json"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pytest.fail("docker compose non disponibile: il gate statico INV-3 non puo essere saltato")
    if result.returncode != 0:
        pytest.fail("docker compose config non e riuscito (output non mostrato)")
    config: dict[str, Any] = json.loads(result.stdout)
    return config, {name: sha256_hex(value) for name, value in sentinels.items()}


def load_raw(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))

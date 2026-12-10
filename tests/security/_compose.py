"""Helpers to render the compose files for the static security gates (INV-2, INV-3).

The rendering never loads the real `.env`: an env-file in a temporary folder carries random
sentinel values for the secrets, so that any interpolation or pass-through shows up in the
rendered config. Only SHA-256 hashes of the sentinels are returned. The output of
`docker compose config` is never printed.
"""

import hashlib
import json
import re
import secrets
import subprocess
from collections.abc import Iterator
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


def hash_hits(text: str, hashes: set[str]) -> bool:
    """True if `text`, its value after the first `=`, or any token hashes to `hashes`.

    Tokens are split on NUL, `=`, whitespace and quotes. The whole string and the part after
    the first `=` are hashed too, so secrets that contain those characters are still found.
    """
    candidates = {text, text.partition("=")[2]}
    candidates.update(re.split(r"[\0=\s\"']+", text))
    return any(c and sha256_hex(c) in hashes for c in candidates)


def walk_strings(node: Any) -> Iterator[str]:
    """Every string in a nested JSON-like structure, including dict keys."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from walk_strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk_strings(item)


SMOKE_LABEL = "llw.test=rag-smoke"  # own label of the throwaway RAG test containers (T-37)


def remove_smoke_leftovers() -> None:
    """Remove containers and volumes left by an interrupted RAG smoke (never the stack's)."""
    ids = docker("ps", "-a", "-q", "--filter", f"label={SMOKE_LABEL}").stdout.decode().split()
    for cid in ids:
        docker("rm", "-f", cid)
    volumes = docker("volume", "ls", "-q", "--filter", "name=llw_rag-smoke-").stdout.decode().split()
    for name in volumes:
        docker("volume", "rm", "-f", name)


def docker(*args: str, timeout: int = 120) -> subprocess.CompletedProcess[bytes]:
    """Run the docker CLI capturing raw bytes. The caller must never print the output."""
    return subprocess.run(["docker", *args], capture_output=True, timeout=timeout, check=False)


def containers(project: str = "llw") -> dict[str, str]:
    """Map compose service name -> container id for the running containers of the project."""
    fmt = '{{.Label "com.docker.compose.service"}} {{.ID}}'
    out = docker(
        "ps", "--filter", f"label=com.docker.compose.project={project}", "--format", fmt
    ).stdout.decode()
    result: dict[str, str] = {}
    for line in out.splitlines():
        name, _, cid = line.partition(" ")
        if name and cid:
            result[name] = cid
    return result

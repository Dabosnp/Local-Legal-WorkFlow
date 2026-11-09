"""INV-3: provider keys only in `litellm`.

Static part: on the rendered compose config (sentinel values, real .env never loaded).
Runtime part (marker `docker`): on the running containers. Secret values are only compared
through SHA-256 hashes and failures use fixed messages (no value ever reaches pytest output).
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from _compose import (
    ROOT,
    compose_files,
    containers,
    docker,
    hash_hits,
    sha256_hex,
    walk_strings,
)

Rendered = tuple[dict[str, Any], dict[str, str]]

ALLOWED_MOUNTS = {
    "anthropic_api_key": {"litellm"},
    "litellm_master_key": {"litellm", "core"},
    "core_internal_key": {"core", "webui"},
    "audit_db_key": {"core"},
}
FORBIDDEN_ENV = ("ANTHROPIC_API_KEY", "LITELLM_MASTER_KEY")


def test_no_env_file_anywhere(rendered: Rendered) -> None:
    config, _ = rendered
    for name, svc in config["services"].items():
        if "env_file" in svc:
            pytest.fail(f"env_file presente nel servizio {name}")


def test_no_provider_key_in_environment(rendered: Rendered) -> None:
    config, _ = rendered
    for name, svc in config["services"].items():
        env = svc.get("environment") or {}
        keys = set(env) if isinstance(env, dict) else {e.split("=", 1)[0] for e in env}
        for forbidden in FORBIDDEN_ENV:
            if forbidden in keys:
                pytest.fail(f"{forbidden} in environment del servizio {name}")


def test_sentinels_absent_from_rendered_config(rendered: Rendered) -> None:
    config, hashes = rendered
    wanted = set(hashes.values())
    for text in walk_strings(config):
        if hash_hits(text, wanted):
            pytest.fail("valore sentinella interpolato nel config renderizzato")


def test_anthropic_secret_is_file_only(rendered: Rendered) -> None:
    config, _ = rendered
    secret = config["secrets"]["anthropic_api_key"]
    assert "environment" not in secret
    assert set(secret) <= {"name", "file"}
    assert "/secrets/" in str(secret["file"]).replace("\\", "/")


def test_secret_mounts_are_restricted(rendered: Rendered) -> None:
    config, _ = rendered
    mounted: dict[str, set[str]] = {name: set() for name in ALLOWED_MOUNTS}
    for svc_name, svc in config["services"].items():
        for entry in svc.get("secrets") or []:
            source = entry["source"] if isinstance(entry, dict) else entry
            mounted.setdefault(source, set()).add(svc_name)
    for secret_name, services in mounted.items():
        allowed = ALLOWED_MOUNTS.get(secret_name, set())
        if not services <= allowed:
            pytest.fail(f"segreto {secret_name} montato in servizi non ammessi")
    assert "litellm" in mounted["anthropic_api_key"]


def test_raw_files_have_no_provider_key_interpolation() -> None:
    pattern = re.compile(r"(?<!\$)\$\{?(ANTHROPIC_API_KEY|LITELLM_MASTER_KEY)\b")
    for path in compose_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line):
                pytest.fail(f"interpolazione di una chiave provider in {path.name}:{number}")


# --- runtime -----------------------------------------------------------------------------


def _secret_hashes() -> set[str]:
    hashes: set[str] = set()
    for name in ("anthropic_api_key", "litellm_master_key"):
        data = Path(ROOT / "secrets" / name).read_text(encoding="utf-8")
        hashes.add(sha256_hex(data))
        del data
    return hashes


def _running() -> dict[str, str]:
    found = containers()
    if not {"core", "anonymizer", "ollama", "litellm", "webui"} <= set(found):
        pytest.fail("stack non completo: servono i 5 container in esecuzione")
    return found


@pytest.mark.docker
def test_runtime_proc_environ_clean_outside_litellm() -> None:
    hashes = _secret_hashes()
    for svc, cid in _running().items():
        if svc == "litellm":
            continue
        result = docker("exec", cid, "cat", "/proc/1/environ")
        if result.returncode != 0:
            pytest.fail(f"lettura di /proc/1/environ non riuscita in {svc}")
        text = result.stdout.decode("utf-8", errors="replace")
        for entry in text.split("\0"):
            name, _, value = entry.partition("=")
            if name in FORBIDDEN_ENV:
                pytest.fail(f"variabile vietata in {svc}: environ")
            if hash_hits(entry, hashes) or hash_hits(value, hashes):
                pytest.fail(f"segreto trovato in {svc}: environ")


@pytest.mark.docker
def test_runtime_docker_inspect_clean_everywhere() -> None:
    hashes = _secret_hashes()
    for svc, cid in _running().items():
        result = docker("inspect", cid)
        if result.returncode != 0:
            pytest.fail(f"docker inspect non riuscito per {svc}")
        info = json.loads(result.stdout)[0]
        config = info["Config"]
        fields = {
            "Env": config.get("Env"),
            "Args": info.get("Args"),
            "Entrypoint": config.get("Entrypoint"),
            "Cmd": config.get("Cmd"),
            "Labels": config.get("Labels"),
        }
        for field, value in fields.items():
            for text in walk_strings(value):
                if hash_hits(text, hashes):
                    pytest.fail(f"segreto trovato in {svc}: {field}")


@pytest.mark.docker
def test_runtime_anthropic_secret_file_only_in_litellm() -> None:
    for svc, cid in _running().items():
        if svc == "litellm":
            continue
        result = docker("exec", cid, "test", "!", "-e", "/run/secrets/anthropic_api_key")
        if result.returncode != 0:
            pytest.fail(f"anthropic_api_key presente in {svc}")

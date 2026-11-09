"""INV-2 (webui part): Open WebUI telemetry, updates and downloads off; topology (ADR 004/009).

Static part on the rendered compose config; runtime part (marker `docker`) on the running
container. Names of the variables verified in the v0.13.3 image (open_webui/config.py, env.py).
"""

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from _compose import containers, docker, hash_hits, sha256_hex, walk_strings

Rendered = tuple[dict[str, Any], dict[str, str]]

EXPECTED_ENV = {
    "ENABLE_PERSISTENT_CONFIG": "false",
    "ENABLE_OPENAI_API": "true",
    "ENABLE_OLLAMA_API": "false",
    "ENABLE_WEB_SEARCH": "false",
    "BYPASS_EMBEDDING_AND_RETRIEVAL": "true",
    "ENABLE_DIRECT_CONNECTIONS": "false",
    "ENABLE_COMMUNITY_SHARING": "false",
    "ENABLE_VERSION_UPDATE_CHECK": "false",
    "OFFLINE_MODE": "true",
    "ENABLE_OTEL": "false",
    "SCARF_NO_ANALYTICS": "true",
    "DO_NOT_TRACK": "true",
    "ANONYMIZED_TELEMETRY": "false",
    "ENABLE_FORWARD_USER_INFO_HEADERS": "true",
    "ENABLE_IMAGE_GENERATION": "false",
    "ENABLE_CODE_INTERPRETER": "false",
    "ENABLE_CODE_EXECUTION": "false",
    # Service requests (title, tags, follow-up, autocomplete) would double the CPU load on the
    # local model and, in the cloud mode, must never ride the chat flow (plan 004, R3-R4).
    "ENABLE_TITLE_GENERATION": "false",
    "ENABLE_TAGS_GENERATION": "false",
    "ENABLE_FOLLOW_UP_GENERATION": "false",
    "ENABLE_AUTOCOMPLETE_GENERATION": "false",
}
CORE_URL = "http://core:8000/v1"
BIND = os.environ.get("BIND_ADDRESS", "127.0.0.1")
# Weak heuristic (declared): absence of these hosts in the logs proves little, because
# the container may fail silently or log less. The banner URL of the project is ignored.
SUSPECT_HOSTS = ("huggingface.co", "api.openai.com", "pypi.org", "github.com", "api.scarf.sh")
BANNER = "https://github.com/open-webui/open-webui"


def _webui(rendered: Rendered) -> dict[str, Any]:
    svc: dict[str, Any] = rendered[0]["services"]["webui"]
    return svc


def test_five_services_present(rendered: Rendered) -> None:
    assert set(rendered[0]["services"]) == {"webui", "core", "anonymizer", "ollama", "litellm"}


def test_expected_environment(rendered: Rendered) -> None:
    env = _webui(rendered)["environment"]
    for name, expected in EXPECTED_ENV.items():
        assert str(env.get(name)).lower() == expected, name


def test_single_core_connection(rendered: Rendered) -> None:
    env = _webui(rendered)["environment"]
    assert env["OPENAI_API_BASE_URLS"] == CORE_URL
    assert len(env["OPENAI_API_BASE_URLS"].split(";")) == 1


def test_no_ollama_url_and_no_inline_api_key(rendered: Rendered) -> None:
    env = _webui(rendered)["environment"]
    for name in ("OLLAMA_BASE_URL", "OLLAMA_BASE_URLS", "OPENAI_API_KEY", "OPENAI_API_KEYS"):
        assert name not in env, name


def test_networks_exact_and_not_llm(rendered: Rendered) -> None:
    networks = set(_webui(rendered)["networks"])
    assert networks == {"internal", "edge"}
    assert "llm" not in networks


def test_single_port_on_bind_address(rendered: Rendered) -> None:
    ports = _webui(rendered)["ports"]
    assert len(ports) == 1
    port = ports[0]
    assert str(port["target"]) == "8080"
    assert str(port["published"]) == "3000"
    assert port["host_ip"] == "127.0.0.1"  # rendered with the default BIND_ADDRESS


def test_secret_present(rendered: Rendered) -> None:
    secrets_ = [s["source"] if isinstance(s, dict) else s for s in _webui(rendered)["secrets"]]
    assert secrets_ == ["core_internal_key"]


def test_wrapper_is_fail_closed(rendered: Rendered) -> None:
    entrypoint = _webui(rendered)["entrypoint"]
    script = str(entrypoint[2]).replace("$$", "$")
    assert script.startswith("set -eu;")
    check = '[ -n "$c" ] || exit 1'
    assert check in script
    assert script.index(check) < script.index("exec bash start.sh")
    assert 'c="$(cat /run/secrets/core_internal_key)"' in script
    assert 'export OPENAI_API_KEYS="$c"' in script


# --- runtime -----------------------------------------------------------------------------


def _container_id() -> str:
    found = containers()
    if "webui" not in found:
        pytest.fail("container webui non in esecuzione")
    return found["webui"]


def _inspect() -> dict[str, Any]:
    result = docker("inspect", _container_id())
    assert result.returncode == 0
    info: dict[str, Any] = json.loads(result.stdout)[0]
    return info


@pytest.mark.docker
def test_runtime_env_and_no_internal_key_in_inspect() -> None:
    info = _inspect()
    env = dict(e.partition("=")[::2] for e in info["Config"]["Env"])
    for name, expected in EXPECTED_ENV.items():
        assert env.get(name, "").lower() == expected, name
    assert env["OPENAI_API_BASE_URLS"] == CORE_URL
    key = (Path(__file__).resolve().parents[2] / "secrets" / "core_internal_key").read_text()
    wanted = {sha256_hex(key)}
    del key
    for text in walk_strings(info["Config"]):
        if hash_hits(text, wanted):
            pytest.fail("chiave interna del core trovata in docker inspect di webui")


@pytest.mark.docker
def test_runtime_networks_exact() -> None:
    nets = set(_inspect()["NetworkSettings"]["Networks"])
    assert nets == {"llw_internal", "llw_edge"}


@pytest.mark.docker
def test_runtime_only_bind_address_port() -> None:
    bindings = _inspect()["HostConfig"]["PortBindings"]
    assert set(bindings) == {"8080/tcp"}
    assert [(b["HostIp"], b["HostPort"]) for b in bindings["8080/tcp"]] == [(BIND, "3000")]


@pytest.mark.docker
def test_runtime_health_endpoint() -> None:
    with urllib.request.urlopen("http://127.0.0.1:3000/health", timeout=10) as response:
        assert response.status == 200


@pytest.mark.docker
def test_runtime_logs_heuristic_no_external_hosts() -> None:
    result = docker("logs", _container_id())
    text = (result.stdout + result.stderr).decode("utf-8", errors="replace").replace(BANNER, "")
    for host in SUSPECT_HOSTS:
        if host in text:
            pytest.fail(f"riferimento a {host} nei log di webui")


@pytest.mark.docker
def test_runtime_task_switches_exist_in_image_and_are_off() -> None:
    """Variables exist in this version, so a rename cannot silently re-enable the tasks."""
    cid = _container_id()
    env = dict(e.partition("=")[::2] for e in _inspect()["Config"]["Env"])
    for name in (
        "ENABLE_TITLE_GENERATION",
        "ENABLE_TAGS_GENERATION",
        "ENABLE_FOLLOW_UP_GENERATION",
        "ENABLE_AUTOCOMPLETE_GENERATION",
    ):
        found = docker(
            "exec", cid, "grep", "-c", f"os.getenv('{name}'", "/app/backend/open_webui/config.py"
        )
        if found.returncode != 0:
            pytest.fail(f"variabile {name} non presente nella versione di Open WebUI in uso")
        assert env.get(name, "").lower() == "false", name

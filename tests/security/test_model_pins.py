"""INV-6 for the models served by Ollama (plan 008, step 10; DEBT T-12): tag and digest fixed."""

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / "config" / "ollama" / "models.lock.json").read_text(encoding="utf-8"))
EMBED = "bge-m3:567m"


def test_lock_pins_bge_m3_by_tag_and_digest() -> None:
    models = LOCK["models"]
    assert EMBED in models
    for tag, entry in models.items():
        assert not tag.endswith(":latest") and ":" in tag
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", entry["digest"])
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", entry["model_layer"])
        assert entry["license"] == "MIT"


def test_embed_model_is_the_same_everywhere() -> None:
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert re.search(rf"^EMBED_MODEL={re.escape(EMBED)}\s*$", env_example, re.M)
    compose = yaml.safe_load((ROOT / "compose.yml").read_text(encoding="utf-8"))
    # The model comes from the lock (RagSettings default), never from a .env override.
    assert "EMBED_MODEL" not in compose["services"]["core"]["environment"]
    from llw_core.rag.settings import RagSettings

    assert RagSettings().embed_model == EMBED


def test_run_ps1_has_no_untagged_bge_m3() -> None:
    run = (ROOT / "run.ps1").read_text(encoding="utf-8")
    assert re.search(r"bge-m3'(?!:)", run) is None
    assert "models.lock.json" in run


@pytest.mark.docker
def test_runtime_ollama_reports_the_locked_digest() -> None:
    import subprocess

    ids = subprocess.run(
        ["docker", "ps", "--filter", "label=com.docker.compose.service=webui", "-q"],
        capture_output=True, text=True, timeout=30, check=False,
    ).stdout.split()  # fmt: skip
    assert ids, "container webui non in esecuzione"
    script = (
        "import json,urllib.request\n"
        "d=json.load(urllib.request.urlopen('http://ollama:11434/api/tags',timeout=20))\n"
        "print([m['digest'] for m in d['models'] if m['name']=='bge-m3:567m'])\n"
    )
    out = subprocess.run(
        ["docker", "exec", "-i", ids[0], "python", "-"], input=script, capture_output=True,
        text=True, timeout=60, check=False,
    )  # fmt: skip
    expected = LOCK["models"][EMBED]["digest"].removeprefix("sha256:")
    assert expected in out.stdout

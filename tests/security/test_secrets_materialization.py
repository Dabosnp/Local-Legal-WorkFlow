"""Sync-Secrets (scripts/secrets.ps1): files written correctly, nothing printed (INV-3).

Skipped only when neither `powershell` nor `pwsh` is installed (this is not the INV-3 gate).
All values are generated at runtime and compared only through SHA-256 hashes.
"""

import base64
import secrets
import shutil
import subprocess
from pathlib import Path

import pytest
from _compose import ROOT, sha256_hex

SHELL = shutil.which("powershell") or shutil.which("pwsh")
pytestmark = pytest.mark.skipif(SHELL is None, reason="powershell/pwsh non disponibile")

SCRIPT = ROOT / "scripts" / "secrets.ps1"


def _run(env_file: Path, secrets_dir: Path) -> subprocess.CompletedProcess[str]:
    assert SHELL is not None
    command = f". '{SCRIPT}'; Sync-Secrets -EnvFile '{env_file}' -SecretsDir '{secrets_dir}'"
    return subprocess.run(
        [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _make_env(tmp_path: Path, lines: list[str]) -> Path:
    env = tmp_path / "test.env"
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return env


def _values() -> tuple[str, str]:
    return "tk" + secrets.token_hex(20), "sk-" + secrets.token_hex(20)


def _fail_if_printed(result: subprocess.CompletedProcess[str], values: tuple[str, ...]) -> None:
    out = result.stdout + result.stderr
    for value in values:
        if value in out:
            pytest.fail("valore di un segreto presente nell'output")


def test_files_written_without_bom_or_newline_and_nothing_printed(tmp_path: Path) -> None:
    anthropic, master = _values()
    env = _make_env(
        tmp_path,
        ["FOO=bar", f"ANTHROPIC_API_KEY={anthropic}", f'LITELLM_MASTER_KEY="{master}"'],
    )
    sdir = tmp_path / "secrets"
    result = _run(env, sdir)
    assert result.returncode == 0
    _fail_if_printed(result, (anthropic, master))
    expected = {
        "anthropic_api_key": sha256_hex(anthropic),
        "litellm_master_key": sha256_hex(master),
    }
    for name in ("anthropic_api_key", "litellm_master_key", "core_internal_key", "audit_db_key"):
        raw = (sdir / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf")
        assert b"\r" not in raw and b"\n" not in raw
        if name in expected:
            assert sha256_hex(raw.decode("utf-8")) == expected[name]
    assert len((sdir / "core_internal_key").read_bytes()) == 64
    assert len(base64.b64decode((sdir / "audit_db_key").read_bytes(), validate=True)) == 32


def test_generated_keys_are_stable_across_runs(tmp_path: Path) -> None:
    anthropic, master = _values()
    env = _make_env(tmp_path, [f"ANTHROPIC_API_KEY={anthropic}", f"LITELLM_MASTER_KEY={master}"])
    sdir = tmp_path / "secrets"
    assert _run(env, sdir).returncode == 0
    first = {n: sha256_hex((sdir / n).read_text()) for n in ("core_internal_key", "audit_db_key")}
    second_run = _run(env, sdir)
    assert second_run.returncode == 0
    second = {n: sha256_hex((sdir / n).read_text()) for n in ("core_internal_key", "audit_db_key")}
    assert first == second
    assert "esistente" in second_run.stdout


@pytest.mark.parametrize("missing", ["ANTHROPIC_API_KEY", "LITELLM_MASTER_KEY"])
def test_missing_variable_fails(tmp_path: Path, missing: str) -> None:
    anthropic, master = _values()
    lines = {"ANTHROPIC_API_KEY": anthropic, "LITELLM_MASTER_KEY": master}
    del lines[missing]
    env = _make_env(tmp_path, [f"{k}={v}" for k, v in lines.items()])
    result = _run(env, tmp_path / "secrets")
    assert result.returncode != 0
    _fail_if_printed(result, (anthropic, master))


def test_empty_variable_fails(tmp_path: Path) -> None:
    _, master = _values()
    env = _make_env(tmp_path, ["ANTHROPIC_API_KEY=", f"LITELLM_MASTER_KEY={master}"])
    assert _run(env, tmp_path / "secrets").returncode != 0


@pytest.mark.parametrize(
    ("anthropic_placeholder", "master_placeholder"),
    [(True, False), (False, True)],
)
def test_placeholders_are_rejected(
    tmp_path: Path, anthropic_placeholder: bool, master_placeholder: bool
) -> None:
    anthropic, master = _values()
    env = _make_env(
        tmp_path,
        [
            "ANTHROPIC_API_KEY=" + ("replace-me" if anthropic_placeholder else anthropic),
            "LITELLM_MASTER_KEY=" + ("sk-change-me" if master_placeholder else master),
        ],
    )
    assert _run(env, tmp_path / "secrets").returncode != 0


def test_master_key_must_start_with_sk(tmp_path: Path) -> None:
    anthropic, _ = _values()
    env = _make_env(
        tmp_path,
        [f"ANTHROPIC_API_KEY={anthropic}", "LITELLM_MASTER_KEY=" + secrets.token_hex(20)],
    )
    assert _run(env, tmp_path / "secrets").returncode != 0


def test_master_key_shorter_than_32_is_rejected(tmp_path: Path) -> None:
    anthropic, _ = _values()
    short = "sk-" + secrets.token_hex(10)  # 23 chars
    env = _make_env(tmp_path, [f"ANTHROPIC_API_KEY={anthropic}", f"LITELLM_MASTER_KEY={short}"])
    result = _run(env, tmp_path / "secrets")
    assert result.returncode != 0
    _fail_if_printed(result, (short,))


def test_inline_comments_are_stripped_like_compose(tmp_path: Path) -> None:
    anthropic, master = _values()
    env = _make_env(
        tmp_path,
        [f"ANTHROPIC_API_KEY={anthropic} # my note", f'LITELLM_MASTER_KEY="{master}" # note'],
    )
    sdir = tmp_path / "secrets"
    result = _run(env, sdir)
    assert result.returncode == 0
    assert sha256_hex((sdir / "anthropic_api_key").read_text()) == sha256_hex(anthropic)
    assert sha256_hex((sdir / "litellm_master_key").read_text()) == sha256_hex(master)


def test_hash_inside_value_without_space_is_kept(tmp_path: Path) -> None:
    anthropic = "tk" + secrets.token_hex(8) + "#" + secrets.token_hex(8)
    _, master = _values()
    env = _make_env(tmp_path, [f"ANTHROPIC_API_KEY={anthropic}", f"LITELLM_MASTER_KEY={master}"])
    sdir = tmp_path / "secrets"
    assert _run(env, sdir).returncode == 0
    assert sha256_hex((sdir / "anthropic_api_key").read_text()) == sha256_hex(anthropic)

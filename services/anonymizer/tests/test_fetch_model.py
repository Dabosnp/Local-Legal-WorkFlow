"""fetch_model.py and the weights lock (plan 006, step 7), with a ``file://`` server in tmp_path."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from llw_anonymizer.weights import DEFAULT_LOCK, WeightsError, load_lock, parse_lock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fetch_model.py"
REPO = "example-org/tiny-model"
REVISION = "0123456789abcdef0123456789abcdef01234567"
CONTENT = {"config.json": b'{"a": 1}\n', "model.safetensors": b"\x00\x01weights\x02"}


def _lock(files: dict[str, bytes], **overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "repo_id": REPO,
        "revision": REVISION,
        "license": "MIT",
        "files": [
            {"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            for name, data in files.items()
        ],
        "labels": {"FULLNAME": "PERSONA", "DATE": None},
        "address_context": [],
        "max_length": 512,
        "stride": 64,
    }
    raw.update(overrides)
    return raw


def _server(tmp_path: Path, files: dict[str, bytes]) -> str:
    base = tmp_path / "server"
    folder = base / REPO / "resolve" / REVISION
    folder.mkdir(parents=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return base.as_uri()


def _run(tmp_path: Path, lock: dict[str, Any], *args: str) -> subprocess.CompletedProcess[str]:
    lock_path = tmp_path / "model.lock.json"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--lock", str(lock_path), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_good_hashes_download_the_files(tmp_path: Path) -> None:
    base = _server(tmp_path, CONTENT)
    dest = tmp_path / "dest"
    result = _run(tmp_path, _lock(CONTENT), "--dest", str(dest), "--base-url", base)
    assert result.returncode == 0
    for name, data in CONTENT.items():
        assert (dest / name).read_bytes() == data
    assert not list(dest.glob("*.partial"))
    again = _run(tmp_path, _lock(CONTENT), "--dest", str(dest), "--base-url", base)
    assert again.returncode == 0 and "scaricati 0" in again.stdout


def test_wrong_hash_fails_and_leaves_no_file(tmp_path: Path) -> None:
    served = dict(CONTENT, **{"model.safetensors": b"tampered weights"})
    base = _server(tmp_path, served)
    lock = _lock(CONTENT)
    lock["files"][1]["size"] = len(served["model.safetensors"])
    dest = tmp_path / "dest"
    result = _run(tmp_path, lock, "--dest", str(dest), "--base-url", base)
    assert result.returncode == 1
    assert not (dest / "model.safetensors").exists()
    assert not list(dest.glob("*.partial"))


def test_bigger_file_than_locked_fails(tmp_path: Path) -> None:
    served = dict(CONTENT, **{"model.safetensors": CONTENT["model.safetensors"] + b"extra"})
    base = _server(tmp_path, served)
    dest = tmp_path / "dest"
    result = _run(tmp_path, _lock(CONTENT), "--dest", str(dest), "--base-url", base)
    assert result.returncode == 1
    assert not (dest / "model.safetensors").exists()


@pytest.mark.parametrize("name", ["training_args.bin", "model.pt", "weights.pkl", "modeling.py"])
def test_pickle_and_code_are_refused(tmp_path: Path, name: str) -> None:
    files = {name: b"x"}
    base = _server(tmp_path, files)
    result = _run(tmp_path, _lock(files), "--dest", str(tmp_path / "d"), "--base-url", base)
    assert result.returncode == 1
    assert not (tmp_path / "d" / name).exists()


def test_short_revision_is_refused(tmp_path: Path) -> None:
    result = _run(tmp_path, _lock(CONTENT, revision="main"), "--dest", str(tmp_path / "d"))
    assert result.returncode == 1


@pytest.mark.parametrize("path", ["../escape.json", "/etc/passwd.json", "C:/x.json", "a\\b.json"])
def test_unsafe_paths_are_refused(tmp_path: Path, path: str) -> None:
    lock = _lock(CONTENT)
    lock["files"][0]["path"] = path
    result = _run(tmp_path, lock, "--dest", str(tmp_path / "d"))
    assert result.returncode == 1


def test_verify_only_detects_an_altered_file(tmp_path: Path) -> None:
    base = _server(tmp_path, CONTENT)
    dest = tmp_path / "dest"
    assert _run(tmp_path, _lock(CONTENT), "--dest", str(dest), "--base-url", base).returncode == 0
    ok = _run(tmp_path, _lock(CONTENT), "--dest", str(dest), "--verify-only")
    assert ok.returncode == 0
    (dest / "config.json").write_bytes(b'{"a": 2}\n')
    bad = _run(tmp_path, _lock(CONTENT), "--dest", str(dest), "--verify-only")
    assert bad.returncode == 1
    assert "config.json" in bad.stdout


def test_verify_only_never_downloads(tmp_path: Path) -> None:
    result = _run(tmp_path, _lock(CONTENT), "--dest", str(tmp_path / "empty"), "--verify-only")
    assert result.returncode == 1
    assert not (tmp_path / "empty").exists()


def test_dest_is_mandatory(tmp_path: Path) -> None:
    assert _run(tmp_path, _lock(CONTENT)).returncode == 1


def test_repository_lock_is_valid() -> None:
    lock = load_lock(DEFAULT_LOCK)
    assert len(lock.revision) == 40
    names = {f.path for f in lock.files}
    assert "model.safetensors" in names and "tokenizer.json" in names
    assert set(lock.labels.values()) <= {"PERSONA", "SOCIETA", "INDIRIZZO", None}


def test_parse_lock_rejects_bad_stride() -> None:
    with pytest.raises(WeightsError):
        parse_lock(_lock(CONTENT, stride=400))

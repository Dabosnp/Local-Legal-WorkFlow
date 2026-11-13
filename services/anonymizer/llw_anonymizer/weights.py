"""Model weights lock (``model.lock.json``): validation, hash checks and download (stdlib only).

Shared by ``scripts/fetch_model.py`` (Docker build stage, host and CI) and by the NER backend,
which checks the hashes again before loading (plan 006, D15). Only safetensors, JSON, text and
sentencepiece files are accepted: never pickle (``.bin``, ``.pt``, ``.pkl``, ``.ckpt``) nor code.
Nothing here logs or prints file contents.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

ALLOWED_SUFFIXES = (".safetensors", ".json", ".txt", ".model")
DEFAULT_LOCK = Path(__file__).resolve().parents[1] / "model.lock.json"
DEFAULT_BASE_URL = "https://huggingface.co"
_REVISION = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1024 * 1024
_TIMEOUT_S = 60


class WeightsError(Exception):
    """Invalid lock or files. Messages are fixed texts with file names only."""


@dataclass(frozen=True)
class LockedFile:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class ModelLock:
    repo_id: str
    revision: str
    files: tuple[LockedFile, ...]
    labels: dict[str, str | None]
    address_context: tuple[str, ...]
    max_length: int
    stride: int


def _safe_relative(path: str) -> bool:
    pure = PurePosixPath(path)
    if pure.is_absolute() or "\\" in path or ":" in path:
        return False
    return bool(pure.parts) and ".." not in pure.parts


def parse_lock(raw: dict[str, Any]) -> ModelLock:
    revision = str(raw.get("revision", ""))
    if not _REVISION.fullmatch(revision):
        raise WeightsError("revisione non valida (servono 40 caratteri esadecimali)")
    repo_id = str(raw.get("repo_id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_id):
        raise WeightsError("repo_id non valido")
    files: list[LockedFile] = []
    for item in raw.get("files", []):
        path = str(item["path"])
        if not _safe_relative(path):
            raise WeightsError("percorso non ammesso nel lock")
        if not path.endswith(ALLOWED_SUFFIXES):
            raise WeightsError("estensione non ammessa nel lock")
        sha = str(item["sha256"])
        if not _SHA256.fullmatch(sha):
            raise WeightsError("sha256 non valido nel lock")
        size = int(item["size"])
        if size <= 0:
            raise WeightsError("dimensione non valida nel lock")
        files.append(LockedFile(path, size, sha))
    if not files:
        raise WeightsError("nessun file nel lock")
    max_length = int(raw.get("max_length", 0))
    stride = int(raw.get("stride", -1))
    if max_length < 16 or not 0 <= stride < max_length // 2:
        raise WeightsError("max_length o stride non validi")
    return ModelLock(
        repo_id=repo_id,
        revision=revision,
        files=tuple(files),
        labels={str(k): (None if v is None else str(v)) for k, v in raw["labels"].items()},
        address_context=tuple(str(x) for x in raw.get("address_context", [])),
        max_length=max_length,
        stride=stride,
    )


def load_lock(path: Path = DEFAULT_LOCK) -> ModelLock:
    return parse_lock(json.loads(path.read_text(encoding="utf-8")))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def file_ok(dest: Path, item: LockedFile) -> bool:
    target = dest / item.path
    return (
        target.is_file()
        and target.stat().st_size == item.size
        and (sha256_file(target) == item.sha256)
    )


def verify_dir(dest: Path, lock: ModelLock) -> list[str]:
    """Names of the locked files that are missing or altered in ``dest`` (empty: all good)."""
    return [item.path for item in lock.files if not file_ok(dest, item)]


def _download(url: str, target: Path, item: LockedFile) -> None:
    partial = target.with_name(target.name + ".partial")
    digest = hashlib.sha256()
    size = 0
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT_S) as response:  # noqa: S310
            with open(partial, "wb") as handle:
                while chunk := response.read(_CHUNK):
                    digest.update(chunk)
                    size += len(chunk)
                    if size > item.size:
                        raise WeightsError("file piu grande del previsto: " + item.path)
                    handle.write(chunk)
        if size != item.size or digest.hexdigest() != item.sha256:
            raise WeightsError("hash o dimensione non corrispondenti: " + item.path)
        os.replace(partial, target)
    finally:
        if partial.exists():
            partial.unlink()


def fetch(dest: Path, lock: ModelLock, base_url: str = DEFAULT_BASE_URL) -> list[str]:
    """Download the missing or altered files; return the names that were downloaded."""
    dest.mkdir(parents=True, exist_ok=True)
    fetched: list[str] = []
    for item in lock.files:
        target = dest / item.path
        if file_ok(dest, item):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        url = f"{base_url.rstrip('/')}/{lock.repo_id}/resolve/{lock.revision}/{item.path}"
        _download(url, target, item)
        fetched.append(item.path)
    return fetched

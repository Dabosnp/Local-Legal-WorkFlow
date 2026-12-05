"""Download or verify the model files listed in ``docling.lock.json`` (stdlib only, plan 008).

Usage:
    python scripts/fetch_docling_models.py --dest <dir> [--verify-only] [--lock <file>]

Used by the ``weights`` stage of the Dockerfile and by the host (tests, ``eval-rag``). Every file
is checked by size and SHA-256; only safetensors, JSON, text and sentencepiece files are
accepted (never pickle). Output: file names and counts only. Exit code 0 on success, 1 on error.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any

DEFAULT_LOCK = Path(__file__).resolve().parents[1] / "docling.lock.json"
BASE_URL = "https://huggingface.co"
ALLOWED_SUFFIXES = (".safetensors", ".json", ".txt", ".model")
_REVISION = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHUNK = 1024 * 1024
_TIMEOUT_S = 60


class LockError(Exception):
    """Invalid lock or files: fixed messages with file names only."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def load_files(lock_path: Path) -> list[tuple[str, str, str, int, str]]:
    """Return (repo_id, revision, relative target path, size, sha256) for every locked file."""
    raw: dict[str, Any] = json.loads(lock_path.read_text(encoding="utf-8"))
    out: list[tuple[str, str, str, int, str]] = []
    for repo in raw["repos"]:
        revision = str(repo["revision"])
        if not _REVISION.fullmatch(revision):
            raise LockError("revisione non valida")
        local_dir = str(repo["local_dir"])
        if "/" in local_dir or ".." in local_dir:
            raise LockError("local_dir non valido")
        for item in repo["files"]:
            path = str(item["path"])
            pure = PurePosixPath(path)
            if pure.is_absolute() or ".." in pure.parts or "\\" in path:
                raise LockError("percorso non ammesso nel lock")
            if not path.endswith(ALLOWED_SUFFIXES):
                raise LockError("estensione non ammessa nel lock")
            if not _SHA256.fullmatch(str(item["sha256"])) or int(item["size"]) <= 0:
                raise LockError("hash o dimensione non validi nel lock")
            out.append(
                (str(repo["repo_id"]), revision, f"{local_dir}/{path}", int(item["size"]),
                 str(item["sha256"]))
            )  # fmt: skip
    if not out:
        raise LockError("nessun file nel lock")
    return out


def _ok(dest: Path, rel: str, size: int, sha: str) -> bool:
    target = dest / rel
    return target.is_file() and target.stat().st_size == size and _sha256(target) == sha


def _download(url: str, target: Path, size: int, sha: str, name: str) -> None:
    partial = target.with_name(target.name + ".partial")
    digest = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT_S) as response:  # noqa: S310
            with open(partial, "wb") as handle:
                while chunk := response.read(_CHUNK):
                    digest.update(chunk)
                    total += len(chunk)
                    if total > size:
                        raise LockError("file piu grande del previsto: " + name)
                    handle.write(chunk)
        if total != size or digest.hexdigest() != sha:
            raise LockError("hash o dimensione non corrispondenti: " + name)
        os.replace(partial, target)
    finally:
        if partial.exists():
            partial.unlink()


def main(argv: list[str]) -> int:
    def option(name: str) -> str | None:
        return (
            argv[argv.index(name) + 1]
            if name in argv and argv.index(name) + 1 < len(argv)
            else None
        )

    dest_value = option("--dest")
    if dest_value is None:
        print("ERRORE: --dest e obbligatorio")
        return 1
    dest = Path(dest_value)
    try:
        files = load_files(Path(option("--lock") or DEFAULT_LOCK))
        if "--verify-only" in argv:
            bad = [rel for _, _, rel, size, sha in files if not _ok(dest, rel, size, sha)]
            for name in bad:
                print(f"File mancante o alterato: {name}")
            if not bad:
                print(f"Modelli verificati ({len(files)} file).")
            return 1 if bad else 0
        fetched = 0
        for repo_id, revision, rel, size, sha in files:
            if _ok(dest, rel, size, sha):
                continue
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            relative_in_repo = rel.split("/", 1)[1]
            url = f"{BASE_URL}/{repo_id}/resolve/{revision}/{relative_in_repo}"
            _download(url, target, size, sha, rel)
            fetched += 1
        print(f"Modelli pronti ({len(files)} file, scaricati {fetched}).")
        return 0
    except LockError as exc:
        print(f"ERRORE: {exc}")
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERRORE: download o lettura non riusciti ({type(exc).__name__})")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

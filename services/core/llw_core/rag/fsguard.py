"""Write guard: the RAG code writes only under the index directory, never under /archive."""

import os
from pathlib import Path


def ensure_within(path: Path, root: Path) -> Path:
    """Return the resolved path if it lies under ``root``; raise ValueError otherwise.

    The message never contains the path (paths of the archive count as content).
    """
    resolved_root = Path(os.path.abspath(root))
    resolved = Path(os.path.abspath(path))
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ValueError("write outside the index directory")
    return resolved


# Evaluation helpers: the only file writes of ``eval_cli`` (report folder and scratch copies).


def write_text_under(base: Path, name: str, text: str) -> None:
    target = ensure_within(base / name, base)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def copy_under(src: Path, base: Path, rel: str, age_s: float) -> Path:
    """Copy a file to ``base/rel`` and give it an old mtime (outside the stability window)."""
    target = ensure_within(base / rel, base)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(src.read_bytes())
    old = target.stat().st_mtime - age_s
    os.utime(target, (old, old))
    return target


def append_under(path: Path, base: Path, extra: bytes, age_s: float) -> None:
    target = ensure_within(path, base)
    target.write_bytes(target.read_bytes() + extra)
    old = target.stat().st_mtime - age_s
    os.utime(target, (old, old))


def remove_tree_under(path: Path, base: Path) -> None:
    import shutil

    shutil.rmtree(ensure_within(path, base), ignore_errors=True)

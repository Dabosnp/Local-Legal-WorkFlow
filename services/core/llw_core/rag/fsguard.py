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

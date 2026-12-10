"""Practices enabled for the cloud (plan 010, step 8; D18, INV-8, INV-11).

A text file outside the repository, mounted read-only in the core, one folder prefix of the
archive per line (``#`` starts a comment). It is read at every request, so an edit takes effect
at once. The list is a guard, not a hint: in ``archivio-cloud-anonimizzato`` the retrieval is
always restricted to these prefixes inside the query (``rel_prefixes_any``), whatever the practice
or the conversation say. An absent or empty list disables the archive for the cloud; a file that
cannot be read stops the request (fail closed). Prefixes are client names: nothing here logs and
no error carries one.
"""

import unicodedata
from pathlib import Path

from llw_core.rag.index import MAX_PREFIXES


class AllowlistError(Exception):
    """The list exists but cannot be read or is not valid; ``str()`` is always empty."""

    def __init__(self) -> None:
        super().__init__()


class CloudAllowlist:
    def __init__(self, path: Path | None) -> None:
        self._path = path

    def load(self) -> tuple[str, ...]:
        if self._path is None:
            return ()
        try:
            raw = self._path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return ()
        except (OSError, UnicodeDecodeError):
            raise AllowlistError from None
        prefixes: dict[str, None] = {}
        for line in raw.splitlines():
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            prefix = unicodedata.normalize("NFC", text.replace("\\", "/")).strip("/").strip()
            if not prefix or any(part in ("", "..", ".") for part in prefix.split("/")):
                raise AllowlistError
            prefixes[prefix] = None
        if len(prefixes) > MAX_PREFIXES:
            raise AllowlistError
        return tuple(prefixes)


def overlaps(node_path: str, prefixes: tuple[str, ...]) -> bool:
    """True when the practice folder contains a listed prefix or is inside one."""
    return any(
        node_path == p or node_path.startswith(p + "/") or p.startswith(node_path + "/")
        for p in prefixes
    )

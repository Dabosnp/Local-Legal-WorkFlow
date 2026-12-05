"""Relative path normalisation and ARCHIVE_PATH_PATTERN metadata (plan 008, step 5, F-51)."""

import unicodedata
from collections.abc import Callable

Matcher = Callable[[str], tuple[str | None, str | None]]
_PLACEHOLDERS = ("{cliente}", "{fascicolo}")


class PatternError(ValueError):
    """Invalid ARCHIVE_PATH_PATTERN (configuration error). Never echoes the value."""


def normalize_rel(rel: str) -> str:
    """NFC, POSIX separators."""
    return unicodedata.normalize("NFC", rel.replace("\\", "/"))


def compile_pattern(pattern: str) -> Matcher:
    """Return a function ``rel_path -> (cliente, fascicolo)``.

    Placeholders map to the directory at the same depth; missing levels give ``None``.
    """
    if not pattern or pattern.startswith("/") or "\\" in pattern:
        raise PatternError("invalid archive path pattern")
    segments = pattern.split("/")
    for index, segment in enumerate(segments):
        if segment in ("", ".."):
            raise PatternError("invalid archive path pattern")
        if segment == "**":
            if index != len(segments) - 1:
                raise PatternError("invalid archive path pattern")
        elif segment not in _PLACEHOLDERS and ("{" in segment or "}" in segment):
            raise PatternError("invalid archive path pattern")
    cliente_at = segments.index("{cliente}") if "{cliente}" in segments else None
    fascicolo_at = segments.index("{fascicolo}") if "{fascicolo}" in segments else None
    literals = {
        i: s for i, s in enumerate(segments) if s not in _PLACEHOLDERS and s not in ("**", "*")
    }

    def match(rel: str) -> tuple[str | None, str | None]:
        dirs = rel.split("/")[:-1]
        if any(i < len(dirs) and dirs[i] != lit for i, lit in literals.items()):
            return (None, None)
        cliente = dirs[cliente_at] if cliente_at is not None and cliente_at < len(dirs) else None
        fascicolo = (
            dirs[fascicolo_at] if fascicolo_at is not None and fascicolo_at < len(dirs) else None
        )
        return (cliente, fascicolo)

    return match

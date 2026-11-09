"""INV-7 / INV-3 secret scan over the files tracked by git.

Prints only file and line number, never the matched value.
"""

import re
import subprocess
import sys
from pathlib import Path

# `.env`, `.env.<anything>` except `.env.example`, and any `secrets/` folder at any depth.
FORBIDDEN_PATH = re.compile(r"(^|/)\.env(\.(?!example$)[^/]+)?$|(^|/)secrets/")

PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_])sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?<![A-Za-z0-9_])sk-[A-Za-z0-9_\-]{20,}"),
)


def scan_text(text: str) -> list[int]:
    """Return the line numbers containing a secret-looking value."""
    return [
        number
        for number, line in enumerate(text.splitlines(), start=1)
        if any(pattern.search(line) for pattern in PATTERNS)
    ]


def is_forbidden_path(rel_path: str) -> bool:
    """True for tracked paths that must never be in git: `.env` or anything under `secrets/`."""
    return FORBIDDEN_PATH.search(rel_path) is not None


def tracked_files(root: Path) -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout
    return [root / name for name in out.decode("utf-8").split("\0") if name]


def main(root: Path | None = None) -> int:
    root = root or Path(__file__).resolve().parents[2]
    failed = False
    for path in tracked_files(root):
        rel = path.relative_to(root).as_posix()
        if is_forbidden_path(rel):
            print(f"{rel}: forbidden tracked path")
            failed = True
            continue  # never read its content
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue  # binary file
        for number in scan_text(data.decode("utf-8", errors="replace")):
            print(f"{path.relative_to(root).as_posix()}:{number}: possible secret")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

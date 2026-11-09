"""INV-6 static check: every compose image must be pinned by digest, never `latest`.

Line-based regex only: it does not cover images built from variables, YAML anchors
or `compose*.yaml` files. Extend it when the compose files arrive.
"""

import re
import sys
from pathlib import Path

IMAGE_LINE = re.compile(r"^\s*(?:-\s*)?image\s*:\s*(?P<value>.*)$")
DIGEST = re.compile(r"@sha256:[0-9a-fA-F]{64}(?![0-9a-fA-F])")
LATEST = re.compile(r":latest(?![\w.-])")


def find_violations(text: str) -> list[str]:
    """Return one message per offending `image:` line, with its line number."""
    violations: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = IMAGE_LINE.match(line)
        if match is None:
            continue
        value = match.group("value").split(" #", 1)[0]
        if LATEST.search(value):
            violations.append(f"line {number}: image uses ':latest'")
        elif DIGEST.search(value) is None:
            violations.append(f"line {number}: image is not pinned by @sha256 digest")
    return violations


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    files = sorted(root.glob("compose*.yml"))
    if not files:
        print("No compose*.yml files found: nothing to check.")
        return 0
    failed = False
    for path in files:
        for violation in find_violations(path.read_text(encoding="utf-8")):
            print(f"{path.name}: {violation}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

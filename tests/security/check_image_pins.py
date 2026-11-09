"""INV-6 static check: every image must be pinned by digest, never `latest`.

Checked files:
- `compose*.yml` / `compose*.yaml` in the repository root, parsed as YAML per service:
  `image` needs an `@sha256:` digest and no `:latest`; `build` without `image` is fine;
  `build` with a local image name (no `/`, e.g. `llw-core:local`) is fine; a service with
  neither `image` nor `build` is a violation, except in override files (anything that is
  not `compose.yml` / `compose.yaml`).
- `services/*/Dockerfile`: `FROM` and `COPY --from=` with an external image need a digest;
  an earlier build stage (`FROM ... AS name`) is allowed.

If a compose file cannot be parsed as YAML the check falls back to a line-based regex
(`image:` lines only), which does not cover `build`, anchors or variables.
"""

import re
import sys
from pathlib import Path
from typing import Any

import yaml

IMAGE_LINE = re.compile(r"^\s*(?:-\s*)?image\s*:\s*(?P<value>.*)$")
DIGEST = re.compile(r"@sha256:[0-9a-fA-F]{64}(?![0-9a-fA-F])")
LATEST = re.compile(r":latest(?![\w.-])")
FROM_LINE = re.compile(
    r"^\s*FROM\s+(?:--\S+\s+)*(?P<image>\S+)(?:\s+AS\s+(?P<stage>\S+))?\s*$", re.IGNORECASE
)
COPY_FROM = re.compile(r"^\s*COPY\s+(?:--\S+\s+)*--from=(?P<image>\S+)", re.IGNORECASE)
BASE_NAMES = {"compose.yml", "compose.yaml"}


def _image_problem(value: str) -> str | None:
    if LATEST.search(value):
        return "image uses ':latest'"
    if DIGEST.search(value) is None:
        return "image is not pinned by @sha256 digest"
    return None


def find_violations(text: str) -> list[str]:
    """Line-based check: one message per offending `image:` line, with its line number."""
    violations: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = IMAGE_LINE.match(line)
        if match is None:
            continue
        value = match.group("value").split(" #", 1)[0]
        problem = _image_problem(value)
        if problem:
            violations.append(f"line {number}: {problem}")
    return violations


def find_compose_violations(text: str, override: bool = False) -> list[str]:
    """YAML-based check per service; falls back to the line-based check on parse errors."""
    try:
        data: Any = yaml.safe_load(text)
    except yaml.YAMLError:
        return find_violations(text)
    if not isinstance(data, dict):
        return find_violations(text)
    services = data.get("services") or {}
    violations: list[str] = []
    for name, svc in services.items():
        svc = svc or {}
        image = svc.get("image")
        build = svc.get("build")
        if image is None:
            if build is None and not override:
                violations.append(f"service {name}: neither image nor build")
            continue
        image = str(image)
        if build is not None and "/" not in image and "@" not in image:
            continue  # locally built image with a local name
        problem = _image_problem(image)
        if problem:
            violations.append(f"service {name}: {problem}")
    return violations


def find_dockerfile_violations(text: str) -> list[str]:
    """FROM and COPY --from= with an external image must carry a digest."""
    stages: set[str] = set()
    violations: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        from_match = FROM_LINE.match(line)
        copy_match = COPY_FROM.match(line)
        image = None
        if from_match:
            image = from_match.group("image")
        elif copy_match:
            image = copy_match.group("image")
        internal = image is not None and (
            image.lower() in stages or image.lower() == "scratch" or image.isdigit()
        )
        if image is not None and not internal:
            problem = _image_problem(image)
            if problem:
                violations.append(f"line {number}: {problem}")
        if from_match and from_match.group("stage"):
            stages.add(from_match.group("stage").lower())
    return violations


def check_root(root: Path) -> list[str]:
    """Return all violations of the repository at `root` as `file: message` strings."""
    out: list[str] = []
    files = sorted([*root.glob("compose*.yml"), *root.glob("compose*.yaml")])
    for path in files:
        text = path.read_text(encoding="utf-8")
        for violation in find_compose_violations(text, override=path.name not in BASE_NAMES):
            out.append(f"{path.name}: {violation}")
    for path in sorted(root.glob("services/*/Dockerfile")):
        for violation in find_dockerfile_violations(path.read_text(encoding="utf-8")):
            out.append(f"{path.relative_to(root).as_posix()}: {violation}")
    return out


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    violations = check_root(root)
    for violation in violations:
        print(violation)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())

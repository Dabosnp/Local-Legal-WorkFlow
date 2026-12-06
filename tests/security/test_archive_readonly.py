"""INV-10: the archive is mounted read-only and the core never writes to it.

Static (rendered compose), AST (the RAG code) and runtime (mounts of the running container).
"""

import ast
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
RAG_DIR = ROOT / "services" / "core" / "llw_core" / "rag"
Rendered = tuple[dict[str, Any], dict[str, str]]

# Modules that may create files: they accept only paths under the index directory.
WRITERS = {"state.py", "index.py", "fsguard.py"}
FORBIDDEN_METHODS = {
    "unlink", "rmdir", "rename", "touch", "chmod", "utime", "write_text", "write_bytes",
    "symlink_to", "hardlink_to", "link_to", "mkdir", "makedirs", "removedirs", "truncate",
    "rmtree", "chown", "lchown", "renames",
}  # fmt: skip
FORBIDDEN_MODULES = {"shutil"}
FORBIDDEN_OS = {
    "remove", "replace", "rename", "renames", "unlink", "rmdir", "mkdir", "makedirs",
    "removedirs", "chmod", "lchmod", "chown", "lchown", "utime", "truncate", "ftruncate",
    "symlink", "link", "mkfifo", "mknod", "sync",
}  # fmt: skip
# Helpers of fsguard that write: only the evaluation CLI may call them (it works on a scratch copy).
FSGUARD_WRITERS = {"write_text_under", "copy_under", "append_under", "remove_tree_under"}
FSGUARD_CALLERS = {"eval_cli.py", "fsguard.py"}


def _archive_mounts(rendered: Rendered) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for name, svc in rendered[0]["services"].items():
        for vol in svc.get("volumes", []):
            if vol.get("target") == "/archive" or "archive" in str(vol.get("source", "")):
                found.setdefault(name, []).append(vol)
    return found


def test_only_core_mounts_the_archive_read_only(rendered: Rendered) -> None:
    mounts = _archive_mounts(rendered)
    assert set(mounts) == {"core"}
    (vol,) = mounts["core"]
    assert vol["type"] == "bind" and vol["target"] == "/archive"
    assert vol["read_only"] is True
    assert vol["bind"]["create_host_path"] is False


def test_no_compose_override_changes_the_mount() -> None:
    for path in ROOT.glob("compose*.y*ml"):
        if path.name == "compose.yml":
            continue
        assert "/archive" not in path.read_text(encoding="utf-8"), path.name


def _calls(path: Path) -> list[tuple[str, str, ast.Call]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[tuple[str, str, ast.Call]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                owner = func.value.id if isinstance(func.value, ast.Name) else ""
                out.append((owner, func.attr, node))
            elif isinstance(func, ast.Name):
                out.append(("", func.id, node))
    return out


def _reserved_references(source: str) -> set[str]:
    """Every way to name a reserved fsguard writer: calls, aliases, imports, getattr strings."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.alias) and node.name.split(".")[-1] in FSGUARD_WRITERS:
            found.add(node.name.split(".")[-1])
        elif isinstance(node, ast.Name) and node.id in FSGUARD_WRITERS:
            found.add(node.id)
        elif isinstance(node, ast.Attribute) and node.attr in FSGUARD_WRITERS:
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and node.value in FSGUARD_WRITERS:
            found.add(str(node.value))
    return found


def _rag_modules() -> list[Path]:
    return sorted(RAG_DIR.glob("*.py"))


@pytest.mark.parametrize("path", _rag_modules(), ids=lambda p: p.name)
def test_rag_code_opens_files_read_only(path: Path) -> None:
    for owner, name, call in _calls(path):
        if name != "open" or owner not in ("", "os", "io", "builtins"):
            continue
        mode: Any = "r"
        if len(call.args) > 1 and isinstance(call.args[1], ast.Constant):
            mode = call.args[1].value
        for kw in call.keywords:
            if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                mode = kw.value.value
        if owner == "os":
            pytest.fail(f"{path.name}: os.open is not allowed")
        assert mode in ("rb", "r"), f"{path.name}: open() with a writing mode"


@pytest.mark.parametrize("path", _rag_modules(), ids=lambda p: p.name)
def test_rag_code_has_no_mutating_file_calls(path: Path) -> None:
    if path.name in WRITERS:
        pytest.skip("writer module: covered by the runtime guard test")
    for owner, name, _ in _calls(path):
        if owner in FORBIDDEN_MODULES:
            pytest.fail(f"{path.name}: shutil is not allowed")
        if owner == "os" and name in FORBIDDEN_OS:
            pytest.fail(f"{path.name}: os.{name} is not allowed")
        if owner != "os" and name in FORBIDDEN_METHODS:
            pytest.fail(f"{path.name}: {name}() is not allowed")


@pytest.mark.parametrize(
    "path",
    sorted(RAG_DIR.parent.rglob("*.py")),
    ids=lambda p: p.relative_to(RAG_DIR.parent).as_posix(),
)
def test_fsguard_writers_are_called_only_by_the_evaluation_cli(path: Path) -> None:
    if path.name in FSGUARD_CALLERS:
        pytest.skip("allowed caller")
    found = _reserved_references(path.read_text(encoding="utf-8"))
    assert not found, f"{path.name}: {sorted(found)} is reserved to eval_cli"


@pytest.mark.parametrize(
    "source",
    [
        "from llw_core.rag.fsguard import write_text_under as w\nw(b, 'x', 'y')",
        "from llw_core.rag.fsguard import copy_under",
        "import llw_core.rag.fsguard as g\ng.append_under(b, 'x', 'y')",
        "import llw_core.rag.fsguard as g\ngetattr(g, 'remove_tree_under')(b, 'x')",
        "f = fsguard.write_text_under",
        "x = {'k': 'write_text_under'}",
    ],
)
def test_the_fsguard_check_catches_aliases_imports_and_getattr(source: str) -> None:
    assert _reserved_references(source)


def test_the_fsguard_check_ignores_unrelated_code() -> None:
    source = "from llw_core.rag.fsguard import ensure_within\nensure_within(a, b)"
    assert not _reserved_references(source)


def test_writer_modules_accept_only_index_paths(tmp_path: Path) -> None:
    from llw_core.rag.fsguard import ensure_within
    from llw_core.rag.state import StateDB

    with pytest.raises(ValueError):
        StateDB(Path("/archive/state.db"), index_dir=tmp_path)
    with pytest.raises(ValueError):
        ensure_within(Path("/archive/x"), tmp_path)
    ensure_within(tmp_path / "state.db", tmp_path)
    from llw_core.rag.fsguard import append_under, copy_under, write_text_under

    # evaluation helpers write only under their base directory
    (tmp_path / "base").mkdir()
    with pytest.raises(ValueError):
        write_text_under(tmp_path / "base", "../escape.txt", "x")
    with pytest.raises(ValueError):
        copy_under(tmp_path / "base", tmp_path / "base", "../escape.bin", 1)
    with pytest.raises(ValueError):
        append_under(tmp_path / "escape.bin", tmp_path / "base", b"x", 1)
    index_module = RAG_DIR / "index.py"
    if index_module.exists():
        source = index_module.read_text(encoding="utf-8")
        assert "ensure_within" in source


def _core_container() -> str:
    out = subprocess.run(
        ["docker", "ps", "--filter", "label=com.docker.compose.service=core", "-q"],
        capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    ids = out.stdout.split()
    if not ids:
        pytest.fail("container core non in esecuzione")
    return ids[0]


@pytest.mark.docker
def test_runtime_archive_is_mounted_ro_and_not_writable() -> None:
    cid = _core_container()
    mounts = subprocess.run(
        ["docker", "exec", cid, "python", "-c", "print(open('/proc/mounts').read())"],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    line = next(ln for ln in mounts.stdout.splitlines() if " /archive " in ln)
    assert line.split()[3].split(",")[0] == "ro"
    probe = subprocess.run(
        ["docker", "exec", cid, "python", "-c", "open('/archive/.llw-write-probe','wb')"],
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert probe.returncode != 0

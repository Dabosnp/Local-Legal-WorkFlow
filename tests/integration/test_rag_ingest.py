"""Smoke test of the RAG ingestion on the real image (plan 008, step 17).

Deviation from the plan, recorded in its Log: the owner's stack keeps its normal archive and its
own ``rag-index`` volume (pointing it at a test archive would pollute the real index). The
incremental behaviour is therefore checked in an isolated ``llw-core`` container (same image,
internal network with ollama, archive mounted read-only from a small COPY of the synthetic
corpus, scratch volume), running the real worker. ``/rag/status`` is probed on the real stack
with metadata only. Only IDs, counts and states are read back from the container.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from _compose import SMOKE_LABEL, containers, remove_smoke_leftovers  # type: ignore[import-not-found]
from _webui_probe import run_in_webui  # type: ignore[import-not-found]

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / ".cache" / "llw-rag-eval" / "corpus"
SMOKE = ROOT / ".cache" / "llw-rag-eval" / "archive-smoke"
IMAGE = os.environ.get("LLW_CORE_IMAGE", "llw-core:local")
BUSYBOX = "busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
MANIFEST = json.loads((ROOT / "eval/rag/corpus.manifest.json").read_text(encoding="utf-8"))
BY_TYPE: dict[str, list[str]] = {}
for _f in MANIFEST["files"]:
    if _f["in_schema"]:
        BY_TYPE.setdefault(_f["type"], []).append(_f["path"])
SCRIPT = (
    "import json,sqlite3,sys,lancedb\n"
    "c=sqlite3.connect('file:/data/rag-index/state.db?mode=ro',uri=True)\n"
    "docs=[list(r) for r in c.execute('select doc_id,state,coalesce(chunks,0),attempts,"
    'coalesce(error_code,""),sha256 from documents order by doc_id\')]\n'
    "counts=dict(c.execute('select state,count(*) from documents group by state').fetchall())\n"
    "rows={}\n"
    "try:\n"
    "    t=lancedb.connect('/data/rag-index/lancedb').open_table('chunks')\n"
    "    ids=t.search().select(['doc_id','chunk_id']).limit(10**6).to_list()\n"
    "    for r in ids: rows.setdefault(r['doc_id'],[]).append(r['chunk_id'])\n"
    "except Exception: pass\n"
    "print(json.dumps({'docs':docs,'counts':counts,'rows':{str(k):v for k,v in rows.items()}}))\n"
)


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["docker", *args], capture_output=True, check=check, timeout=600)


class Smoke:
    def __init__(self, name: str, volume: str) -> None:
        self.name, self.volume = name, volume

    def state(self) -> dict[str, object]:
        out = docker("exec", self.name, "/app/.venv/bin/python", "-c", SCRIPT).stdout
        return json.loads(out.decode().strip().splitlines()[-1])  # type: ignore[no-any-return]

    def wait_idle(self, timeout: int = 420) -> dict[str, object]:
        end = time.monotonic() + timeout
        last: dict[str, object] = {}
        while time.monotonic() < end:
            try:
                last = self.state()
            except (subprocess.CalledProcessError, ValueError, IndexError):
                time.sleep(3)
                continue
            counts: dict[str, int] = last["counts"]  # type: ignore[assignment]
            if counts.get("queued", 0) == 0 and counts.get("processing", 0) == 0 and counts:
                time.sleep(7)  # one more scan interval: nothing new may appear
                again = self.state()
                if again["counts"] == last["counts"]:
                    return again
            time.sleep(4)
        pytest.fail("ingestione non terminata nel tempo massimo")

    def logs(self) -> str:
        res = docker("logs", self.name, check=False)
        return (res.stdout + res.stderr).decode("utf-8", "replace")


def _copy(rel: str) -> Path:
    target = SMOKE / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(CORPUS / rel, target)
    old = time.time() - 3600
    os.utime(target, (old, old))
    return target


def _sha(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


@pytest.fixture
def smoke() -> Iterator[Smoke]:
    found = containers()
    if "ollama" not in found:
        pytest.fail("stack non attivo: .\\run.ps1 up e .\\run.ps1 models-pull")
    if not CORPUS.is_dir():
        pytest.fail("corpus assente: eseguire .\\run.ps1 eval-rag una volta")
    remove_smoke_leftovers()
    shutil.rmtree(SMOKE, ignore_errors=True)
    suffix = uuid.uuid4().hex[:8]
    name, volume = f"llw-rag-smoke-{suffix}", f"llw_rag-smoke-{suffix}"
    docker("volume", "create", volume)
    docker("run", "--rm", "--network", "none", "-v", f"{volume}:/v", BUSYBOX,
           "chown", "-R", "10001:10001", "/v")  # fmt: skip
    try:
        for rel in BY_TYPE["pdf-text"][:3] + BY_TYPE["pdf-scan"][:1] + BY_TYPE["docx"][:1]:
            _copy(rel)
        for rel in BY_TYPE["pdf-encrypted"] + BY_TYPE["pdf-corrupt"]:
            _copy(rel)
        docker(
            "run", "-d", "--name", name, "--label", SMOKE_LABEL, "--network", "llw_internal",
            "--read-only",
            "--tmpfs", "/tmp", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "10001:10001", "--memory", "4g",
            "-e", "ARCHIVE_SCAN_INTERVAL_S=5", "-e", "STABILITY_WINDOW_S=0",
            "-v", f"{SMOKE}:/archive:ro", "-v", f"{volume}:/data/rag-index",
            "-v", f"{ROOT / 'config/ollama/models.lock.json'}:/app/models.lock.json:ro",
            IMAGE, "/app/.venv/bin/python", "-m", "llw_core.rag.worker",
        )  # fmt: skip
        yield Smoke(name, volume)
    finally:
        docker("rm", "-f", name, check=False)
        docker("volume", "rm", "-f", volume, check=False)
        shutil.rmtree(SMOKE, ignore_errors=True)


@pytest.mark.docker
def test_rag_ingestion_smoke(smoke: Smoke) -> None:
    initial = {p: _sha(SMOKE / p) for p in SMOKE.rglob("*") if p.is_file()}
    state = smoke.wait_idle()
    docs: list[list[object]] = state["docs"]  # type: ignore[assignment]
    counts: dict[str, int] = state["counts"]  # type: ignore[assignment]
    assert counts.get("indexed") == 5 and counts.get("failed") == 2
    assert sorted(str(d[4]) for d in docs if d[1] == "failed") == ["corrupted", "encrypted"]
    rows: dict[str, list[str]] = state["rows"]  # type: ignore[assignment]
    for doc_id, st, chunks, *_ in docs:
        if st == "indexed":
            ids = rows[str(doc_id)]
            assert len(ids) == chunks and len(set(ids)) == len(ids) and chunks > 0

    # INV-10: archive mounted read-only in the container, files on the host untouched.
    mounts = docker("exec", smoke.name, "/app/.venv/bin/python", "-c",
                    "print(open('/proc/mounts').read())").stdout.decode()  # fmt: skip
    assert next(ln for ln in mounts.splitlines() if " /archive " in ln).split()[3].startswith("ro")
    assert {p: _sha(p) for p in initial} == initial

    # incremental: add one file, modify one, rename one, delete one
    ids_before = {str(d[5]): d[0] for d in docs}
    text_files = sorted(p for p in initial if p.suffix == ".pdf" and "cifrat" not in p.name
                        and "corrott" not in p.name)  # fmt: skip
    victim_modify, victim_rename, victim_delete = text_files[0], text_files[1], text_files[2]
    new_rel = BY_TYPE["pdf-text"][3]
    rename_id = next(d[0] for d in docs if d[5] == initial[victim_rename][0])
    pattern = re.compile(rf'"doc_id": {rename_id}[,}}]')
    docs_events_before = len(pattern.findall(smoke.logs()))
    with victim_modify.open("ab") as fh:
        fh.write(b"\n%smoke-change\n")
    victim_rename.replace(victim_rename.with_name("Documento rinominato.pdf"))
    victim_delete.unlink()
    _copy(new_rel)
    state = smoke.wait_idle()
    docs2: list[list[object]] = state["docs"]  # type: ignore[assignment]
    by_id = {d[0]: d for d in docs2}
    modify_id = next(d[0] for d in docs if d[5] == initial[victim_modify][0])
    delete_id = next(d[0] for d in docs if d[5] == initial[victim_delete][0])
    assert by_id[modify_id][1] == "indexed" and by_id[modify_id][5] != initial[victim_modify][0]
    assert by_id[rename_id][1] == "indexed" and by_id[rename_id][5] == initial[victim_rename][0]
    assert len(pattern.findall(smoke.logs())) == docs_events_before  # no new embedding
    assert by_id[delete_id][1] == "deleted" and by_id[delete_id][2] == 0
    assert str(delete_id) not in state["rows"]  # type: ignore[operator]
    assert len(docs2) == len(docs) + 1 and ids_before  # one new document
    new_state = [d for d in docs2 if d[0] not in {x[0] for x in docs}]
    assert new_state and new_state[0][1] == "indexed"

    # reindex of one folder (same row the API writes): only that folder is processed again
    folder = victim_modify.relative_to(SMOKE).parts[0]
    sha_to_doc = {str(d[5]): int(str(d[0])) for d in docs2}  # type: ignore[call-overload]
    inside: set[int] = set()
    outside: set[int] = set()
    for path in SMOKE.rglob("*"):
        if path.is_file():
            doc = sha_to_doc[_sha(path)[0]]
            (inside if path.relative_to(SMOKE).parts[0] == folder else outside).add(doc)
    assert len(inside) >= 2 and outside, "the corpus subset must span two top-level folders"

    def events(doc_id: int) -> int:
        return len(re.findall(rf'"doc_id": {doc_id}[,}}]', smoke.logs()))

    before = {doc_id: events(doc_id) for doc_id in inside | outside}
    docker("exec", smoke.name, "/app/.venv/bin/python", "-c",
           "import sqlite3,time;c=sqlite3.connect('/data/rag-index/state.db',timeout=30);"
           "c.execute(\"insert into reindex_requests(scope,rel_prefix,requested_by,requested_at)"
           f" values ('folder','{folder}','smoke',?)\",(time.time(),));c.commit()")  # fmt: skip
    time.sleep(12)
    state = smoke.wait_idle()
    assert state["counts"].get("indexed", 0) >= 5  # type: ignore[attr-defined]
    after = {doc_id: events(doc_id) for doc_id in inside | outside}
    assert {d: after[d] - before[d] for d in inside} == dict.fromkeys(inside, 1)
    assert {d: after[d] - before[d] for d in outside} == dict.fromkeys(outside, 0)

    # restart in the middle of an indexing round: resume without duplicated chunks
    for rel in BY_TYPE["pdf-text"][4:6] + BY_TYPE["docx"][1:2]:
        _copy(rel)
    time.sleep(7)
    docker("restart", smoke.name)
    state = smoke.wait_idle()
    rows = state["rows"]  # type: ignore[assignment]
    for doc_id, st, chunks, *_ in state["docs"]:  # type: ignore[misc]
        if st == "indexed":
            ids = rows[str(doc_id)]
            assert len(ids) == chunks and len(set(ids)) == len(ids)

    # INV-5: the worker logs carry no folder or file names of the corpus
    log = smoke.logs()
    names = {part for p in SMOKE.rglob("*") for part in p.relative_to(SMOKE).parts}
    names |= {Path(rel).stem for rel in BY_TYPE["pdf-text"][:6]}
    assert '"event": "rag_doc"' in log and '"event": "rag_scan"' in log
    for name in names:
        assert name not in log, "nome di file o cartella nei log"


@pytest.mark.docker
def test_rag_status_on_the_real_stack_is_admin_only() -> None:
    found = containers()
    if "core" not in found:
        pytest.fail("core non in esecuzione")
    admin = {"X-OpenWebUI-User-Id": "smoke-admin", "X-OpenWebUI-User-Role": "admin"}
    user = {"X-OpenWebUI-User-Id": "smoke-user", "X-OpenWebUI-User-Role": "user"}
    assert run_in_webui("GET", "/rag/status", headers=admin)["status"] == 200
    assert run_in_webui("GET", "/rag/status", headers=user)["status"] == 403
    assert run_in_webui("GET", "/rag/status", headers=admin, key=None)["status"] == 401

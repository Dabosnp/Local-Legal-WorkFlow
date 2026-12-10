"""Runtime smoke of the retrieval on the real image (plan 009, step 18).

Same scheme as the ingestion smoke: an isolated ``llw-core`` container (internal network with
ollama, ``--read-only``, no capabilities, user 10001, archive mounted read-only from a COPY of
the synthetic corpus, scratch volume) indexes five documents with the real worker; then a probe
run inside the container asks five questions with the real bge-m3 and ``LOCAL_MODEL`` and prints
ONLY booleans, counts and outcomes. The owner's stack and its volumes are never touched.
"""

import json
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _compose import SMOKE_LABEL, containers, remove_smoke_leftovers  # type: ignore[import-not-found]

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / ".cache" / "llw-rag-eval" / "corpus"
ARCHIVE = ROOT / ".cache" / "llw-rag-eval" / "retrieval-smoke"
IMAGE = os.environ.get("LLW_CORE_IMAGE", "llw-core:local")
BUSYBOX = "busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
EVAL = ROOT / "eval" / "rag"
MANIFEST = json.loads((EVAL / "corpus.manifest.json").read_text(encoding="utf-8"))
TYPES = {f["path"]: f["type"] for f in MANIFEST["files"]}
DEV = json.loads((EVAL / "gold_questions.json").read_text(encoding="utf-8"))["questions"]

PROBE = '''
import asyncio, json, sys
from pathlib import Path
import httpx
from llw_core.rag.access import AllowAllFilter
from llw_core.rag.archive_prompt import ARCHIVE_SYSTEM_PROMPT, build_context_message
from llw_core.rag.citations import CitationFilter, SourceRef
from llw_core.rag.index import ChunkReader, IndexSpec
from llw_core.rag.query_embed import QueryEmbedder
from llw_core.rag.retrieve import Retriever
from llw_core.rag.settings import load_rag_settings
from llw_core.rag.state import StateDB

cfg = json.loads(sys.stdin.read())
s = load_rag_settings()
state = StateDB(Path("/data/rag-index/state.db"), index_dir=Path("/data/rag-index"))
meta = state.get_index_meta()
reader = ChunkReader.open(
    s.index_dir, state, IndexSpec(s.embed_model, s.embed_model_digest, 1024, meta.chunker_version)
)

async def main():
    out = {"questions": []}
    async with httpx.AsyncClient() as client:
        retriever = Retriever(s, reader, QueryEmbedder(s, client), AllowAllFilter())
        for q in cfg["questions"]:
            res = await retriever.retrieve(None, q["question"], q["filters"])
            paths = [p.rel_path for p in res.passages]
            item = {
                "id": q["id"], "outcome": res.outcome, "passages": len(paths),
                "expected_found": any(p == q["expected"] for p in paths) if q["expected"] else None,
                "filter_ok": all(q["filter_in_path"].lower() in p.lower().split("/")[0]
                                 for p in paths) if q["filter_in_path"] else None,
            }
            if q["generate"] and res.outcome == "ok":
                body = {
                    "model": cfg["model"], "stream": False, "think": False,
                    "options": {"temperature": 0, "seed": 42},
                    "messages": [
                        {"role": "system", "content": ARCHIVE_SYSTEM_PROMPT},
                        {"role": "system", "content": build_context_message(res.passages)},
                        {"role": "user", "content": q["question"]},
                    ],
                }
                r = await client.post(s.ollama_url + "/api/chat", json=body, timeout=900)
                text = r.json()["message"]["content"]
                f = CitationFilter({p.label: SourceRef.from_passage(p) for p in res.passages})
                f.feed(text)
                f.finish()
                item["citations_valid"] = f.valid
                item["labels_all_retrieved"] = all(
                    l in {p.label for p in res.passages} for l in f.shown_labels
                )
            out["questions"].append(item)
    print(json.dumps(out))

asyncio.run(main())
'''


def docker(*args: str, check: bool = True, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["docker", *args], capture_output=True, check=check, timeout=1800, input=stdin
    )


def _pick() -> tuple[list[str], list[dict[str, Any]]]:
    """Five documents of the dev gold set (three PDF, two DOCX) and the questions about them."""
    chosen: dict[str, dict[str, Any]] = {}
    for q in DEV:
        if q["kind"] != "answerable":
            continue
        path = q["expected"][0]["path"]
        kind = TYPES[path]
        have = [TYPES[p] for p in chosen]
        if kind == "pdf-text" and have.count("pdf-text") < 3 or kind == "docx" and have.count("docx") < 2:
            chosen.setdefault(path, q)
    questions: list[dict[str, Any]] = []
    for n, (path, q) in enumerate(list(chosen.items())[:3]):
        questions.append({"id": f"a{n}", "question": q["question"], "expected": path,
                          "filters": {}, "filter_in_path": None, "generate": n == 0})  # fmt: skip
    path, q = next(iter(chosen.items()))
    client = path.split("/")[0]
    questions.append({"id": "filter", "question": q["question"], "expected": path,
                      "filters": {"cliente": client.split(" ")[0]},
                      "filter_in_path": client.split(" ")[0], "generate": False})  # fmt: skip
    nothing = next(x for x in DEV if x["kind"] == "unanswerable")
    questions.append({"id": "none", "question": nothing["question"], "expected": None,
                      "filters": {}, "filter_in_path": None, "generate": False})  # fmt: skip
    return list(chosen), questions


class Smoke:
    def __init__(self, name: str, volume: str) -> None:
        self.name, self.volume = name, volume

    def indexed(self) -> int:
        script = (
            "import json,sqlite3;c=sqlite3.connect('file:/data/rag-index/state.db?mode=ro',uri=True);"
            "print(json.dumps(dict(c.execute('select state,count(*) from documents group by state')"
            ".fetchall())))"
        )
        res = docker("exec", self.name, "/app/.venv/bin/python", "-c", script, check=False)
        text = res.stdout.decode().strip()
        return int(json.loads(text).get("indexed", 0)) if res.returncode == 0 and text else 0

    def logs(self) -> str:
        res = docker("logs", self.name, check=False)
        return (res.stdout + res.stderr).decode("utf-8", "replace")


@pytest.fixture
def smoke() -> Iterator[tuple[Smoke, list[str], list[dict[str, Any]]]]:
    found = containers()
    if "ollama" not in found:
        pytest.fail("stack non attivo: .\\run.ps1 up e .\\run.ps1 models-pull")
    if "core" not in found:
        pytest.fail("core non attivo")
    if not CORPUS.is_dir():
        pytest.fail("corpus assente: eseguire .\\run.ps1 eval-rag una volta")
    remove_smoke_leftovers()
    shutil.rmtree(ARCHIVE, ignore_errors=True)
    docs, questions = _pick()
    for rel in docs:
        target = ARCHIVE / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CORPUS / rel, target)
        old = time.time() - 3600
        os.utime(target, (old, old))
    suffix = uuid.uuid4().hex[:8]
    name, volume = f"llw-rag-smoke-{suffix}", f"llw_rag-smoke-{suffix}"
    docker("volume", "create", volume)
    docker("run", "--rm", "--network", "none", "-v", f"{volume}:/v", BUSYBOX,
           "chown", "-R", "10001:10001", "/v")  # fmt: skip
    try:
        docker(
            "run", "-d", "--name", name, "--label", SMOKE_LABEL, "--network", "llw_internal",
            "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "10001:10001", "--memory", "4g",
            "-e", "ARCHIVE_SCAN_INTERVAL_S=5", "-e", "STABILITY_WINDOW_S=0",
            "-v", f"{ARCHIVE}:/archive:ro", "-v", f"{volume}:/data/rag-index",
            "-v", f"{ROOT / 'config/ollama/models.lock.json'}:/app/models.lock.json:ro",
            IMAGE, "/app/.venv/bin/python", "-m", "llw_core.rag.worker",
        )  # fmt: skip
        yield Smoke(name, volume), docs, questions
    finally:
        docker("rm", "-f", name, check=False)
        docker("volume", "rm", "-f", volume, check=False)
        shutil.rmtree(ARCHIVE, ignore_errors=True)


def _local_model() -> str:
    """LOCAL_MODEL of the running core container (only the model name is read)."""
    core = containers()["core"]
    env = docker("inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", core).stdout.decode()
    for line in env.splitlines():
        if line.startswith("LOCAL_MODEL="):
            return line.split("=", 1)[1]
    pytest.fail("LOCAL_MODEL non impostato nel core")


@pytest.mark.docker
def test_retrieval_smoke(smoke: tuple[Smoke, list[str], list[dict[str, Any]]]) -> None:
    box, docs, questions = smoke
    end = time.monotonic() + 900
    while box.indexed() < len(docs):
        if time.monotonic() > end:
            pytest.fail("ingestione non terminata nel tempo massimo")
        time.sleep(5)
    time.sleep(7)
    cfg = {"questions": questions, "model": _local_model()}
    res = docker("exec", "-i", box.name, "/app/.venv/bin/python", "-c", PROBE,
                 stdin=json.dumps(cfg).encode(), check=False)  # fmt: skip
    assert res.returncode == 0, "sonda non riuscita"
    out = json.loads(res.stdout.decode().strip().splitlines()[-1])
    by_id = {q["id"]: q for q in out["questions"]}
    for key in ("a0", "a1", "a2"):
        assert by_id[key]["outcome"] == "ok" and by_id[key]["passages"] >= 1, key
    assert sum(bool(by_id[k]["expected_found"]) for k in ("a0", "a1", "a2")) >= 2
    assert by_id["a0"].get("labels_all_retrieved") is True  # INV-9: no label without a passage
    assert by_id["none"]["outcome"] == "not_found" and by_id["none"]["passages"] == 0
    assert by_id["filter"]["outcome"] == "ok" and by_id["filter"]["filter_ok"] is True

    # INV-5: neither file names nor question text in the logs of the container
    logs = box.logs()
    for secret in (".pdf", ".docx", "fattura", "Tribunale"):
        if secret in logs:
            pytest.fail("percorso o testo nei log del container")
    # INV-10: the archive stays read-only and untouched on the host
    mounts = docker("exec", box.name, "/app/.venv/bin/python", "-c",
                    "print(open('/proc/mounts').read())").stdout.decode()  # fmt: skip
    assert next(ln for ln in mounts.splitlines() if " /archive " in ln).split()[3].startswith("ro")

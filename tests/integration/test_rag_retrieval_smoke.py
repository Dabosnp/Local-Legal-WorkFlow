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
DEV_INVOICE = "330/2023"  # synthetic number; only the outcome (not the answer) is asserted

PROBE = '''
import asyncio, json, sys
from pathlib import Path
import httpx
from llw_core.rag.access import AllowAllFilter
from llw_core.rag.archive_prompt import ARCHIVE_SYSTEM_PROMPT, QUESTION_REMINDER, build_context_message
from llw_core.rag.citations import CitationFilter, SourceRef
from llw_core.rag.index import ChunkReader, IndexSpec
from llw_core.rag.query_embed import QueryEmbedder
from llw_core.rag.retrieve import RetrievalScope, Retriever
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.practice import PracticeMatcher
from llw_core.rag.practice_state import practice_header, resolve
from llw_core.rag.query_filters import parse_question
from llw_core.rag.relevance import FileNameMatcher
from llw_core.rag.settings import load_rag_settings
from llw_core.rag.state import StateDB

cfg = json.loads(sys.stdin.read())
s = load_rag_settings()
state = StateDB(Path("/data/rag-index/state.db"), index_dir=Path("/data/rag-index"))
meta = state.get_index_meta()
reader = ChunkReader.open(
    s.index_dir, state, IndexSpec(s.embed_model, s.embed_model_digest, 1024, meta.chunker_version)
)

class Msg:
    def __init__(self, role, text):
        self.role, self._text = role, text

    def text(self):
        return self._text


async def practice_probe(retriever, matcher, files, p):
    history = []
    if p["history"]:
        node = matcher.catalog.node(p["history"])
        history = [Msg("assistant", practice_header(node) + "risposta")]
    parsed = parse_question(p["question"])
    resolution = resolve([*history, Msg("user", p["question"])], parsed, matcher)
    item = {"id": p["id"], "source": resolution.source, "outcome": "none", "passages": 0,
            "in_scope": None, "relevance_path": "none",
            "practice": resolution.node.path if resolution.node else None}
    if resolution.source in ("ambiguous", "too_many"):
        return item
    node = resolution.node
    scope = RetrievalScope(rel_prefix=node.path if node else None,
                           practice_terms=resolution.terms, established=node is not None,
                           file_matcher=files)
    res = await retriever.retrieve(None, parsed.question, parsed.filters, scope)
    item.update(outcome=res.outcome, passages=len(res.passages), relevance_path=res.relevance_path)
    if node is not None:
        item["in_scope"] = all(x.rel_path.startswith(node.path + "/") for x in res.passages)
    return item


async def main():
    out = {"questions": [], "practice": []}
    catalog = FolderCatalog.from_paths(state.indexed_paths())
    matcher, files = PracticeMatcher(catalog), FileNameMatcher(catalog)
    async with httpx.AsyncClient() as client:
        retriever = Retriever(s, reader, QueryEmbedder(s, client), AllowAllFilter())
        for q in [x for x in cfg["questions"] if "history" not in x]:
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
                        {"role": "user", "content": q["question"] + QUESTION_REMINDER},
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
        for p in [x for x in cfg["questions"] if "history" in x]:
            out["practice"].append(await practice_probe(retriever, matcher, files, p))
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
    docs = list(chosen)
    _add_practice_questions(docs, questions)
    nothing = next(x for x in DEV if x["kind"] == "unanswerable")
    questions.append({"id": "none", "question": nothing["question"], "expected": None,
                      "filters": {}, "filter_in_path": None, "generate": False})  # fmt: skip
    return docs, questions


def _typo(client: str) -> str:
    word = max((w for w in client.split(" ")[:-1] if len(w) >= 5), key=len)
    return client.replace(word, word + word[-1], 1)


def _add_practice_questions(docs: list[str], questions: list[dict[str, Any]]) -> None:
    """Plan 010, step 13: practice named, with a typo, ambiguous, overview and reset.

    A sixth document, in a folder with the same fascicolo code as one already chosen but of
    another client, makes the ambiguity real. Only booleans and outcomes are asserted.
    """
    first = docs[0]
    client, fascicolo = first.split("/")[0], first.split("/")[1]
    other = next(
        f["path"]
        for f in MANIFEST["files"]
        if f["in_schema"] and f["type"] in ("pdf-text", "docx") and f["path"] not in docs
        and f["path"].split("/")[1] == fascicolo and f["path"].split("/")[0] != client
    )
    docs.append(other)
    invoice = DEV_INVOICE
    base = f"Quale somma e richiesta per la fattura n. {invoice}"
    plan = [
        ("p_named", f"{base} nella pratica {client}?", None),
        ("p_typo", f"{base} nella pratica {_typo(client)}?", None),
        ("p_overview", f"pratica {client}", None),
        ("p_ambiguous", f"Quale somma e richiesta nella pratica {fascicolo}?", None),
        ("p_reset", f"tutto l'archivio: {base}", client),
    ]
    for pid, text, history in plan:
        questions.append({"id": pid, "question": text, "history": history, "client": client})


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

    # Plan 010: practice recognition, scoped search, ambiguity without search, overview, reset
    practice = {p["id"]: p for p in out["practice"]}
    client = next(q["client"] for q in questions if q["id"] == "p_named")
    for key in ("p_named", "p_typo"):
        assert practice[key]["source"] == "question" and practice[key]["practice"].split("/")[0] == client, key
        assert practice[key]["in_scope"] is True, key  # every passage is inside the practice
    assert practice["p_named"]["outcome"] == "ok" and practice["p_named"]["passages"] >= 1
    assert practice["p_overview"]["relevance_path"] == "practice_overview"
    assert practice["p_overview"]["outcome"] == "ok" and practice["p_overview"]["in_scope"] is True
    assert practice["p_ambiguous"]["source"] in ("ambiguous", "too_many")
    assert practice["p_ambiguous"]["passages"] == 0 and practice["p_ambiguous"]["outcome"] == "none"
    assert practice["p_reset"]["source"] == "reset" and practice["p_reset"]["practice"] is None

    # INV-5: neither file names nor question text in the logs of the container
    logs = box.logs()
    names = [q["client"] for q in questions if "client" in q]
    for secret in (".pdf", ".docx", "fattura", "Tribunale", *names, *(n.split(" ")[0] for n in names)):
        if secret in logs:
            pytest.fail("percorso o testo nei log del container")
    # INV-10: the archive stays read-only and untouched on the host
    mounts = docker("exec", box.name, "/app/.venv/bin/python", "-c",
                    "print(open('/proc/mounts').read())").stdout.decode()  # fmt: skip
    assert next(ln for ln in mounts.splitlines() if " /archive " in ln).split()[3].startswith("ro")

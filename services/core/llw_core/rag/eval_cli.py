"""RAG ingestion evaluation inside the core image (plan 008, step 16; D13, D15, D16).

Mounts (all set by ``run.ps1 eval-rag``): the synthetic corpus read-only on ``/archive``, a
scratch index volume on ``/data/rag-index``, ``eval/rag`` read-only on ``/eval`` and the report
folder on ``/out``. The container has no internet access and no secret. The report holds only
counts, durations and metrics: never a path or a text (INV-5).
"""

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from llw_core.logging_json import configure_logging
from llw_core.rag.access import AllowAllFilter
from llw_core.rag.archive_prompt import (
    ARCHIVE_SYSTEM_PROMPT,
    QUESTION_REMINDER,
    build_context_message,
)
from llw_core.rag.chunking import DocChunker
from llw_core.rag.citations import CitationFilter, SourceRef
from llw_core.rag.convert import ConverterProcess
from llw_core.rag.embed import EmbedClient
from llw_core.rag.fsguard import append_under, copy_under, remove_tree_under, write_text_under
from llw_core.rag.index import ChunkIndex, ChunkReader, IndexSpec
from llw_core.rag.query_embed import QueryEmbedder
from llw_core.rag.quiet_logs import silence_third_party
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope, RetrievedPassage, Retriever
from llw_core.rag.settings import RagSettings, load_rag_settings
from llw_core.rag.state import StateDB
from llw_core.rag.worker import Worker, apply_resource_limits

_log = logging.getLogger("llw_core.rag.eval")
OCR_SIMILARITY = 0.85
TOP_K = 10
EVAL_DIR = Path("/eval")
OUT_DIR = Path("/out")


def _peak_memory_mb() -> float | None:
    for name in ("memory.peak", "memory.max_usage_in_bytes"):
        for base in ("/sys/fs/cgroup", "/sys/fs/cgroup/memory"):
            try:
                return int((Path(base) / name).read_text().strip()) / 1_048_576
            except (OSError, ValueError):
                continue
    return None


def _build(settings: RagSettings, index_dir: Path, archive: Path) -> tuple[Worker, Any]:
    state = StateDB(index_dir / "state.db", index_dir=index_dir)
    chunker = DocChunker(
        settings.docling_artifacts_path / "BAAI--bge-m3", settings.chunk_max_tokens
    )
    spec = IndexSpec(settings.embed_model, settings.embed_model_digest, 1024, chunker.version)
    index = ChunkIndex.open(index_dir, state, spec, archive)
    converter = ConverterProcess(settings, ocr_enabled=settings.ocr_enabled)
    embed = EmbedClient(settings)
    worker = Worker(settings, state, converter, chunker, embed, index)
    return worker, (state, index, converter, embed, chunker)


def _ingest(worker: Worker, state: StateDB, manifest: dict[str, Any]) -> dict[str, Any]:
    """Run the worker until the queue is empty; return per-type timings (no paths)."""
    started = time.monotonic()
    worker.run_once()
    elapsed = time.monotonic() - started
    types = {f["path"]: f["type"] for f in manifest["files"]}
    per_type: dict[str, dict[str, float]] = {}
    for doc in state.all_documents():
        kind = types.get(doc.rel_path, "other")
        entry = per_type.setdefault(kind, {"documents": 0, "pages": 0, "chunks": 0, "seconds": 0.0})
        entry["seconds"] = round(entry["seconds"] + worker.doc_seconds.get(doc.doc_id, 0.0), 1)
        entry["documents"] += 1
        entry["pages"] += doc.pages or 0
        entry["chunks"] += doc.chunks or 0
    return {"ingest_seconds": round(elapsed, 1), "per_type": per_type}


def _chunks_by_path(state: StateDB, index: ChunkIndex) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for doc in state.all_documents():
        if doc.state == "indexed":
            out[doc.rel_path] = index.rows_for_doc(doc.doc_id)
    return out


def _measure(
    split: str, gold: dict[str, Any], manifest: dict[str, Any], state: StateDB,
    index: ChunkIndex, embed: EmbedClient, extra: dict[str, float] | None = None,
) -> dict[str, Any]:  # fmt: skip
    from llw_eval_rag import metrics as m
    from llw_eval_rag import report as rep

    types = {f["path"]: f["type"] for f in manifest["files"]}
    chunks_by_path = _chunks_by_path(state, index)
    questions = [q for q in gold["questions"] if q["kind"] == "answerable"]
    text_q = [q for q in questions if types[q["expected"][0]["path"]] != "pdf-scan"]
    scan_q = [q for q in questions if types[q["expected"][0]["path"]] == "pdf-scan"]
    expected_text = [e for q in text_q for e in q["expected"]]
    expected_scan = [e for q in scan_q for e in q["expected"]]
    access = AllowAllFilter()
    ranked = []
    for q in text_q:
        vector = embed.embed([q["question"]])[0]
        ranked.append(index.search_dense(vector, TOP_K, access))
    first = [q["expected"][0] for q in text_q]
    ranked_text = [index.search_text(q["question"], TOP_K, access) for q in text_q]
    same_doc = sum(
        any(row["rel_path"] == exp["path"] for row in rows)
        for rows, exp in zip(ranked, first, strict=True)
    )
    low_expected = {
        f["path"] for f in manifest["files"] if f["low_text"] and f["split"] in (split, "none")
    }
    flagged = {d.rel_path for d in state.all_documents() if d.low_text and d.state == "indexed"}
    metrics = {
        "chunk_coverage": m.chunk_coverage(expected_text, chunks_by_path),
        "page_accuracy": m.page_accuracy(expected_text, chunks_by_path),
        "ocr_snippet_recall": m.ocr_snippet_recall(expected_scan, chunks_by_path, OCR_SIMILARITY),
        "recall_at_5": m.recall_at_k(ranked, first, 5),
        "mrr": m.mrr(ranked, first),
        "doc_recall_at_10": same_doc / len(first) if first else 0.0,
        "fts_recall_at_5": m.recall_at_k(ranked_text, first, 5),
        "fts_mrr": m.mrr(ranked_text, first),
        "low_text_flagged": m.low_text_flagged(flagged, low_expected),
    }
    metrics.update(extra or {})  # hybrid retrieval, "not found", citations (plan 009)
    counts = state.counts()
    return rep.build_report(
        split,
        {
            "documents": sum(counts[k] for k in ("indexed", "failed", "skipped", "queued")),
            "questions": len(questions),
            "scanned_questions": len(scan_q),
            "chunks": index.count(),
            "indexed": counts["indexed"],
            "failed": counts["failed"],
            "skipped": counts["skipped"],
            "low_text": counts["low_text"],
        },
        metrics,
    )


def _passage_row(p: RetrievedPassage) -> dict[str, Any]:
    return {
        "rel_path": p.rel_path, "text": p.text, "page_start": p.page_start,
        "page_end": p.page_end, "section": p.section, "paragraph": p.paragraph,
        "paragraph_end": p.paragraph_end,
    }  # fmt: skip


async def _generate(
    client: httpx.AsyncClient, settings: RagSettings, model: str, question: str,
    passages: list[RetrievedPassage],
) -> str:  # fmt: skip
    """The answer of the local model, with the same messages as `archivio-locale` (D5)."""
    messages = [
        {"role": "system", "content": ARCHIVE_SYSTEM_PROMPT},
        {"role": "system", "content": build_context_message(passages)},
        {"role": "user", "content": question + QUESTION_REMINDER},
    ]
    payload = {
        "model": model, "messages": messages, "stream": False, "think": False,
        "options": {"temperature": 0, "seed": 42},
    }  # fmt: skip
    response = await client.post(f"{settings.ollama_url}/api/chat", json=payload, timeout=600)
    response.raise_for_status()
    return str(response.json()["message"]["content"])


async def _retrieval_pass(
    gold: dict[str, Any], retriever: Retriever, client: httpx.AsyncClient | None,
    settings: RagSettings, model: str, gold_version: str, generate: bool,
) -> tuple[dict[str, float], dict[str, float]]:  # fmt: skip
    """Hybrid retrieval, "not found" and (optionally) citations on a gold file (plan 009).

    Returns the metrics and the latency figures (milliseconds, never per question).
    """
    from llw_eval_rag import metrics as m

    questions = gold["questions"]
    results: list[RetrievalResult] = []
    for q in questions:
        results.append(await retriever.retrieve(None, q["question"], q.get("filters", {})))
    kinds = [q["kind"] for q in questions]
    outcomes = [r.outcome for r in results]
    answerable = [
        (q, r) for q, r in zip(questions, results, strict=True) if q["kind"] == "answerable"
    ]
    ranked = [[_passage_row(p) for p in r.passages] for _, r in answerable]
    first = [q["expected"][0] for q, _ in answerable]
    metrics: dict[str, float] = {
        "hybrid_recall_at_5": m.recall_at_k(ranked, first, 5),
        "hybrid_mrr": m.mrr(ranked, first),
        "not_found_accuracy": m.not_found_accuracy(kinds, outcomes),
        "false_not_found_rate": m.false_not_found_rate(kinds, outcomes),
    }
    if generate and client is not None:
        shown_labels: list[list[str]] = []
        retrieved_labels: list[set[str]] = []
        shown_sources: list[list[dict[str, Any]]] = []
        expected_all: list[list[dict[str, Any]]] = []
        for q, r in zip(questions, results, strict=True):
            if r.outcome != "ok":
                continue
            text = await _generate(client, settings, model, q["question"], r.passages)
            verified = CitationFilter({p.label: SourceRef.from_passage(p) for p in r.passages})
            verified.feed(text)
            verified.finish()
            used = list(verified.shown_labels)
            shown_labels.append(used)
            retrieved_labels.append({p.label for p in r.passages})
            by_label = {p.label: p for p in r.passages}
            shown_sources.append([_passage_row(by_label[label]) for label in used])
            if q["kind"] == "answerable":
                expected_all.append(q["expected"])
        metrics["citation_validity"] = m.citation_validity(shown_labels, retrieved_labels)
        metrics["answer_has_citation"] = m.answer_has_citation(shown_labels)
        answerable_shown = [
            s for (q, r), s in zip(
                [(q, r) for q, r in zip(questions, results, strict=True) if r.outcome == "ok"],
                shown_sources, strict=True,
            ) if q["kind"] == "answerable"
        ]  # fmt: skip
        metrics["citation_accuracy"] = m.citation_accuracy(expected_all, answerable_shown)
    times = sorted(r.retrieval_ms for r in results)
    latency = {
        f"retrieval_ms_p50_{gold_version}": float(times[len(times) // 2]) if times else 0.0,
        f"retrieval_ms_p95_{gold_version}": float(times[int(len(times) * 0.95)]) if times else 0.0,
    }
    return metrics, latency


async def _practice_pass(
    gold: dict[str, Any], retriever: Retriever, state: StateDB
) -> dict[str, float]:
    """Gold v3 (plan 010, D17): practice recognition as in the chat, then retrieval in scope."""
    from llw_eval_rag import metrics as m

    from llw_core.rag.catalog import FolderCatalog
    from llw_core.rag.practice import PracticeMatcher
    from llw_core.rag.practice_state import resolve
    from llw_core.rag.query_filters import parse_question
    from llw_core.rag.relevance import FileNameMatcher

    catalog = FolderCatalog.from_paths(state.indexed_paths())
    matcher, files = PracticeMatcher(catalog), FileNameMatcher(catalog)
    expected: list[str | None] = []
    got: list[str | None] = []
    kinds: list[str] = []
    outcomes: list[str] = []
    ranked: list[list[dict[str, Any]]] = []
    first: list[dict[str, Any]] = []
    paths: dict[str, int] = {}
    for q in gold["questions"]:
        parsed = parse_question(q["question"])
        resolution = resolve([], parsed, matcher)
        expected.append(q["expected_practice"])
        if resolution.source in ("ambiguous", "too_many"):
            got.append("ambiguous")
            continue
        got.append(resolution.node.path if resolution.node else None)
        scope = RetrievalScope(
            rel_prefix=resolution.node.path if resolution.node else None,
            practice_terms=resolution.terms,
            established=resolution.node is not None,
            file_matcher=files,
        )
        result = await retriever.retrieve(None, parsed.question, parsed.filters, scope)
        paths[result.relevance_path] = paths.get(result.relevance_path, 0) + 1
        kinds.append(q["kind"])
        outcomes.append(result.outcome)
        if q["kind"] == "answerable":
            ranked.append([_passage_row(p) for p in result.passages])
            first.append(q["expected"][0])
    metrics: dict[str, float] = {
        "practice_accuracy": m.practice_accuracy(expected, got),
        "practice_wrong_restriction": m.practice_wrong_restriction(expected, got),
        "hybrid_recall_at_5": m.recall_at_k(ranked, first, 5),
        "not_found_accuracy": m.not_found_accuracy(kinds, outcomes),
        "false_not_found_rate": m.false_not_found_rate(kinds, outcomes),
    }
    for name, count in sorted(paths.items()):
        metrics[f"relevance_path_{name}"] = float(count)  # distribution, as counts
    return metrics


async def _all_retrieval(
    settings: RagSettings, reader: ChunkReader, splits: list[str],
    files: dict[str, tuple[str, str, str]], generate: bool, model: str, state: StateDB,
) -> tuple[dict[tuple[str, str], dict[str, float]], dict[str, float]]:  # fmt: skip
    """Retrieval (and citations) for every split and gold version, with one HTTP client."""
    out: dict[tuple[str, str], dict[str, float]] = {}
    latency: dict[str, float] = {}
    async with httpx.AsyncClient() as client:
        retriever = Retriever(settings, reader, QueryEmbedder(settings, client), AllowAllFilter())
        for split in splits:
            for version, name in zip(("v1", "v2", "v3"), files[split], strict=True):
                gold = json.loads((EVAL_DIR / name).read_text(encoding="utf-8"))
                if version == "v3":
                    out[(split, version)] = await _practice_pass(gold, retriever, state)
                    continue
                metrics, times = await _retrieval_pass(
                    gold, retriever, client, settings, model, f"{split}_{version}", generate
                )
                out[(split, version)] = metrics
                latency.update(times)
    return out, latency


def _bench_modify(settings: RagSettings, manifest: dict[str, Any], archive: Path) -> dict[str, Any]:
    """Time "file modified -> indexed" on a small writable copy (never on the archive)."""
    workdir = Path(tempfile.mkdtemp(prefix="bench-"))
    try:
        root, idx = workdir / "archive", workdir / "idx"
        picks = [f for f in manifest["files"] if f["type"] == "pdf-text" and f["in_schema"]][:2]
        for f in picks:
            copy_under(archive / f["path"], root, f["path"], 3600)
        local = settings.model_copy(
            update={"archive_root": root, "index_dir": idx, "stability_window_s": 0}
        )
        worker, parts = _build(local, idx, root)
        try:
            worker.run_once()
            append_under(root / picks[0]["path"], root, b"\n%bench\n", 3000)
            started = time.monotonic()
            worker.run_once()
            seconds = time.monotonic() - started
        finally:
            parts[2].close()
        return {"modified_to_indexed_seconds": round(seconds, 1)}
    finally:
        remove_tree_under(workdir, workdir)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--splits", default="dev")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--chunk-max-tokens", type=int, default=0)
    parser.add_argument("--generate", action="store_true")  # citations with LOCAL_MODEL (D17)
    args = parser.parse_args(argv)
    configure_logging()
    logging.getLogger().setLevel(logging.WARNING)  # the report is the only output
    silence_third_party()
    sys.path.insert(0, str(EVAL_DIR))
    from llw_eval_rag import report as rep

    settings = load_rag_settings()
    if args.chunk_max_tokens:
        settings = settings.model_copy(update={"chunk_max_tokens": args.chunk_max_tokens})
    settings = settings.model_copy(update={"stability_window_s": 0})
    apply_resource_limits(settings)
    manifest = json.loads((EVAL_DIR / "corpus.manifest.json").read_text(encoding="utf-8"))
    worker, (state, index, converter, embed, _chunker) = _build(
        settings, settings.index_dir, settings.archive_root
    )
    status = embed.check_model()
    if status != "ok":
        print(f"modello di embedding non pronto: {status}")
        converter.close()
        return 1
    try:
        timing = _ingest(worker, state, manifest)
        timing["peak_memory_mb"] = _peak_memory_mb()
        timing["embedding_chunks_per_s"] = None
        files = {
            "dev": ("gold_questions.json", "gold_questions_v2.json", "gold_questions_v3.json"),
            "holdout": (
                "holdout_questions.json",
                "holdout_questions_v2.json",
                "holdout_questions_v3.json",
            ),
        }
        splits = args.splits.split(",")
        model = os.environ.get("LOCAL_MODEL", "")
        if args.generate and not model:
            print("LOCAL_MODEL non impostato: generazione non possibile")
            return 1
        reader = ChunkReader.open(settings.index_dir, state, IndexSpec(
            settings.embed_model, settings.embed_model_digest, 1024, _chunker.version
        ))  # fmt: skip
        retrieval, latency = asyncio.run(
            _all_retrieval(settings, reader, splits, files, args.generate, model, state)
        )
        timing["latency_ms"] = latency
        for split in splits:
            gold = json.loads((EVAL_DIR / files[split][0]).read_text(encoding="utf-8"))
            report = _measure(split, gold, manifest, state, index, embed, retrieval[(split, "v1")])
            write_text_under(OUT_DIR, f"report-{split}.json", json.dumps(report, indent=1))
            print(f"{split}: " + ", ".join(f"{k}={v}" for k, v in report["metrics"].items()))
            gold_v2 = json.loads((EVAL_DIR / files[split][1]).read_text(encoding="utf-8"))
            counts = {"questions": len(gold_v2["questions"])}
            report_v2 = rep.build_report(split, counts, retrieval[(split, "v2")], gold="v2")
            write_text_under(OUT_DIR, f"report-{split}-v2.json", json.dumps(report_v2, indent=1))
            print(f"{split} v2: " + ", ".join(f"{k}={v}" for k, v in report_v2["metrics"].items()))
            gold_v3 = json.loads((EVAL_DIR / files[split][2]).read_text(encoding="utf-8"))
            counts3 = {"questions": len(gold_v3["questions"])}
            report_v3 = rep.build_report(split, counts3, retrieval[(split, "v3")], gold="v3")
            write_text_under(OUT_DIR, f"report-{split}-v3.json", json.dumps(report_v3, indent=1))
            print(f"{split} v3: " + ", ".join(f"{k}={v}" for k, v in report_v3["metrics"].items()))
        rows = [row for doc_rows in _chunks_by_path(state, index).values() for row in doc_rows]
        probe = rows[:64]
        if probe:
            t0 = time.monotonic()
            embed.embed([str(c["text"]) for c in probe])
            timing["embedding_chunks_per_s"] = round(len(probe) / (time.monotonic() - t0), 2)
        if args.bench:
            timing.update(_bench_modify(settings, manifest, settings.archive_root))
        timing["settings"] = {
            "rag_num_threads": settings.rag_num_threads,
            "chunk_max_tokens": settings.chunk_max_tokens,
            "cpu_count": os.cpu_count() or 0,
        }
        write_text_under(OUT_DIR, "timing.json", json.dumps(timing, indent=1))
        print("timing: " + json.dumps({k: v for k, v in timing.items() if k != "per_type"}))
    finally:
        converter.close()
    return 0


# --- private measurement on real documents (plan 010, step 12) -----------------------------------
# The writes of the results live here (the only module allowed to use the fsguard writers); the
# logic and the formats are in ``private_eval``. Output: counts and metrics only (INV-5, INV-7).

PRIVATE_DIR = Path("/private")


async def _private_retrieval(parts_arg: str, generate: bool) -> int:
    from datetime import date

    from llw_core.rag.private_eval import (
        PARTS,
        PrivateEvalError,
        details_text,
        format_report,
        load_gold,
        run_questions,
        summarise,
    )
    from llw_core.rag.service import LazyRetrieval

    try:
        rows = load_gold(PRIVATE_DIR / "domande.csv")
    except PrivateEvalError as exc:
        print(f"domande.csv: {exc}")
        return 1
    parts = [p for p in parts_arg.split(",") if p in PARTS]
    if not parts:
        print("parte non valida")
        return 1
    settings = load_rag_settings()
    model = os.environ.get("LOCAL_MODEL", "")
    if generate and not model:
        print("LOCAL_MODEL non impostato: generazione non possibile")
        return 1

    def factory(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout)

    retrieval = LazyRetrieval(settings, factory, read_only=True)
    try:
        async with httpx.AsyncClient() as client:

            async def answer(question: str, passages: list[RetrievedPassage]) -> str:
                return await _generate(client, settings, model, question, passages)

            selected = [r for r in rows if r.part in parts]
            outcomes = await run_questions(selected, retrieval, answer if generate else None)
    finally:
        await retrieval.aclose()
    by_part = {p: summarise([o for o in outcomes if o.row.part == p]) for p in parts}
    for line in format_report(by_part):
        print(line)
    print(
        f"relevance_min_coverage={settings.relevance_min_coverage} "
        f"relevance_threshold={settings.relevance_min_similarity}"
    )
    try:
        name = f"risultati-{date.today().isoformat()}.json"
        write_text_under(PRIVATE_DIR / "risultati", name, details_text(outcomes, by_part))
    except OSError:
        print("dettaglio non scritto")
        return 1
    return 0


async def _private_anon() -> int:
    from datetime import date

    from llw_core.rag.private_eval import (
        PrivateEvalError,
        format_anon_report,
        load_anon_values,
        measure_anon,
    )

    folder = PRIVATE_DIR / "anon"
    try:
        values = load_anon_values(folder / "valori.csv", folder)
    except PrivateEvalError as exc:
        print(f"valori.csv: {exc}")
        return 1
    url = os.environ.get("ANONYMIZER_URL", "http://anonymizer:8000").rstrip("/") + "/analyze"
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as client:

        async def analyze(text: str) -> str | None:
            body = {"text": text, "conversation_id": "private-eval", "known_entities": []}
            try:
                response = await client.post(url, json=body)
                if response.status_code != 200:
                    return None
                return str(response.json()["pseudonymized_text"])
            except (httpx.HTTPError, ValueError, KeyError):
                return None

        summary = await measure_anon(folder, values, analyze)
    for line in format_anon_report(summary):
        print(line)
    try:
        name = f"anon-{date.today().isoformat()}.json"
        write_text_under(PRIVATE_DIR / "risultati", name, json.dumps(summary, indent=1))
    except OSError:
        print("dettaglio non scritto")
        return 1
    return 0


def private_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    retrieval = sub.add_parser("private-retrieval")
    retrieval.add_argument("--parts", default="taratura,verifica")
    retrieval.add_argument("--generate", action="store_true")
    sub.add_parser("private-anon")
    args = parser.parse_args(argv)
    configure_logging()
    logging.getLogger().setLevel(logging.WARNING)
    silence_third_party()
    try:
        if args.command == "private-retrieval":
            return asyncio.run(_private_retrieval(args.parts, args.generate))
        return asyncio.run(_private_anon())
    except (OSError, ValueError):
        print("misura non riuscita")
        return 1


if __name__ == "__main__":
    if sys.argv[1:2] and sys.argv[1].startswith("private-"):
        sys.exit(private_main(sys.argv[1:]))
    sys.exit(main(sys.argv[1:]))

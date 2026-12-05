"""RAG ingestion benchmark and extrapolation (plan 008, step 16; D16).

The measurement itself runs inside the core image (``llw_core.rag.eval_cli``) on the synthetic
corpus: run ``$env:LLW_EVAL_BENCH='1'; .\run.ps1 eval-rag`` first. This script reads the
``timing.json`` it leaves in ``.cache/llw-rag-eval/out``, computes pages per minute per file type
and extrapolates to 5,000 pages (70% text, 30% scans). It prints only numbers, never content.

    uv run --project services/core python benchmarks/rag_ingest.py --report .cache/llw-rag-eval/bench.json
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = 5000
TEXT_SHARE = 0.7
BUDGET_HOURS = 8.0
BUDGET_MODIFIED_S = 300.0
BUDGET_MEMORY_MB = 3072.0


def _rate(entry: dict[str, float]) -> float | None:
    if not entry or not entry.get("seconds") or not entry.get("pages"):
        return None
    return entry["pages"] / (entry["seconds"] / 60)


def build(timing: dict[str, object]) -> dict[str, object]:
    per_type: dict[str, dict[str, float]] = timing["per_type"]  # type: ignore[assignment]
    rates = {name: _rate(entry) for name, entry in per_type.items()}
    text, scan = rates.get("pdf-text"), rates.get("pdf-scan")
    hours = None
    if text and scan:
        minutes = PAGES * TEXT_SHARE / text + PAGES * (1 - TEXT_SHARE) / scan
        hours = round(minutes / 60, 2)
    docx = per_type.get("docx", {})
    result: dict[str, object] = {
        "pages_per_minute": {k: (round(v, 1) if v else None) for k, v in rates.items()},
        "docx_chunks_per_minute": (
            round(docx["chunks"] / (docx["seconds"] / 60), 1) if docx.get("seconds") else None
        ),
        "embedding_chunks_per_s": timing.get("embedding_chunks_per_s"),
        "peak_memory_mb": timing.get("peak_memory_mb"),
        "modified_to_indexed_seconds": timing.get("modified_to_indexed_seconds"),
        "extrapolated_hours_for_5000_pages": hours,
        "settings": timing.get("settings"),
    }
    memory = result["peak_memory_mb"]
    modified = result["modified_to_indexed_seconds"]
    result["budget"] = {
        "hours_le_8": hours is not None and hours <= BUDGET_HOURS,
        "modified_le_300s": isinstance(modified, int | float) and modified <= BUDGET_MODIFIED_S,
        "memory_le_3gb": isinstance(memory, int | float) and memory <= BUDGET_MEMORY_MB,
    }
    return result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timing", type=Path, default=ROOT / ".cache/llw-rag-eval/out/timing.json")
    parser.add_argument("--report", type=Path, default=ROOT / ".cache/llw-rag-eval/bench.json")
    args = parser.parse_args(argv)
    if not args.timing.is_file():
        print("Nessuna misura: eseguire con LLW_EVAL_BENCH=1 .\run.ps1 eval-rag")
        return 2
    result = build(json.loads(args.timing.read_text(encoding="utf-8")))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

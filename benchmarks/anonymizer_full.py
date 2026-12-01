"""NF-05 benchmark, full pipeline: rules + NER model on the 2,000-word synthetic document.

Loads the model once, runs 3 warm-up and 20 measured ``pipeline.analyze`` calls and prints a JSON
with counts and timings, never content. Run with:
    uv run --project services/anonymizer python benchmarks/anonymizer_full.py
Environment: ``ANON_MODEL_DIR`` (default ``.cache/llw-models/current``), ``ANON_NUM_THREADS``
(default 12).
"""

import importlib
import json
import os
import platform
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "eval" / "anonymization", ROOT / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_anonymizer.entities import Span  # noqa: E402
from llw_anonymizer.pipeline import analyze  # noqa: E402
from llw_eval_anon.gold import load_gold  # noqa: E402

WARMUP = 3
RUNS = 20


class _Timed:
    """Wraps a backend and records the duration of every ``predict`` call."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_ms = 0.0

    def predict(self, text: str) -> list[Span]:
        start = time.perf_counter()
        try:
            result: list[Span] = self._inner.predict(text)
        finally:
            self.last_ms = (time.perf_counter() - start) * 1000
        return result


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[int(0.95 * (len(ordered) - 1))]


def main() -> int:
    gold = load_gold(ROOT / "eval" / "anonymization" / "gold_entities.json")
    text = next(d.text for d in gold.documents if d.doc_id == "bench-2000")
    model_dir = Path(os.environ.get("ANON_MODEL_DIR") or ROOT / ".cache" / "llw-models" / "current")
    threads = int(os.environ.get("ANON_NUM_THREADS") or "12")
    module: Any = importlib.import_module("llw_anonymizer.ner.hf_backend")
    load_start = time.perf_counter()
    backend = _Timed(module.load(model_dir, threads))
    load_s = time.perf_counter() - load_start
    for _ in range(WARMUP):
        analyze(text, [], backend)
    total: list[float] = []
    model: list[float] = []
    entities = 0
    for _ in range(RUNS):
        start = time.perf_counter()
        result = analyze(text, [], backend)
        total.append((time.perf_counter() - start) * 1000)
        model.append(backend.last_ms)
        entities = len(result.spans)
    report = {
        "words": len(text.split()),
        "chars": len(text),
        "entities": entities,
        "load_s": round(load_s, 2),
        "median_ms": round(statistics.median(total), 1),
        "p95_ms": round(_p95(total), 1),
        "model_ms_p95": round(_p95(model), 1),
        "threads": threads,
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

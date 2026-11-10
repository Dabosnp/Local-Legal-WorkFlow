"""NF-05 benchmark, rules part only: detect + pseudonymize on the 2,000-word synthetic document.

Prints a JSON with counts and timings, never content. Run with:
    uv run --project services/anonymizer python benchmarks/anonymizer_rules.py
"""

import json
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "eval" / "anonymization", ROOT / "services" / "anonymizer"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from llw_anonymizer.pseudonymize import pseudonymize  # noqa: E402
from llw_anonymizer.rules import detect  # noqa: E402
from llw_eval_anon.gold import load_gold  # noqa: E402

WARMUP = 5
RUNS = 50


def main() -> int:
    gold = load_gold(ROOT / "eval" / "anonymization" / "gold_entities.json")
    text = next(d.text for d in gold.documents if d.doc_id == "bench-2000")
    for _ in range(WARMUP):
        pseudonymize(text, detect(text))
    timings: list[float] = []
    entities = 0
    for _ in range(RUNS):
        start = time.perf_counter()
        spans = detect(text)
        pseudonymize(text, spans)
        timings.append((time.perf_counter() - start) * 1000)
        entities = len(spans)
    timings.sort()
    report = {
        "words": len(text.split()),
        "chars": len(text),
        "entities": entities,
        "median_ms": round(statistics.median(timings), 2),
        "p95_ms": round(timings[int(0.95 * (len(timings) - 1))], 2),
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

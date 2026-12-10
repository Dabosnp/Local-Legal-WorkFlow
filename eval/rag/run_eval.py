"""Compare an evaluation report with baseline and thresholds (plan 008, D15).

Exit codes: 0 gates met, 1 gate below threshold or regression, 2 no report (the measurement did
not run), 3 report without baseline. Only metric names and numbers are printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from llw_eval_rag import report as rep


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=HERE.parents[1] / ".cache/llw-rag-eval/out")
    parser.add_argument("--baseline", type=Path, default=HERE / "baseline.json")
    parser.add_argument("--thresholds", type=Path, default=HERE / "thresholds.json")
    args = parser.parse_args(argv)
    report_files = sorted(args.report.glob("report-*.json")) if args.report.is_dir() else []
    if args.report.is_file():
        report_files = [args.report]
    if not report_files:
        print("Misura della pipeline non ancora disponibile")
        return 2
    thresholds = json.loads(args.thresholds.read_text(encoding="utf-8"))
    baselines = (
        json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline.is_file() else None
    )
    status = 0
    for path in report_files:
        report = json.loads(path.read_text(encoding="utf-8"))
        rep.assert_no_content(report)
        base = None
        if baselines is not None:
            key = rep.baseline_key(report)
            base = baselines.get(key) if "split" not in baselines else baselines
        code = rep.compare(report, base, thresholds)
        label = rep.baseline_key(report)
        print(f"{label}: " + ", ".join(f"{k}={v}" for k, v in report["metrics"].items()))
        for line in rep.gate_lines(report, base, thresholds):
            print(f"{label}: {line}")
        print(f"{label}: esito {code}")
        status = max(status, code) if code != 3 else (3 if status == 0 else status)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

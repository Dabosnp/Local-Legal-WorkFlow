"""Command line of eval-anon. The detector is injected, so this package never imports the rules."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Sequence
from pathlib import Path

from llw_eval_anon.baseline import (
    baseline_from_report,
    check_gate,
    corpus_digest,
    load_baseline,
    load_thresholds,
    recall_drops,
)
from llw_eval_anon.gold import GoldSet, load_gold
from llw_eval_anon.metrics import Prediction, Report, evaluate

# Types the deterministic rules are expected to cover (PERSONA, SOCIETA, INDIRIZZO: plan 006).
RULE_TYPES: tuple[str, ...] = (
    "CF",
    "PIVA",
    "IBAN",
    "RG",
    "TARGA",
    "TELEFONO",
    "EMAIL",
    "DATA_NASCITA",
)

Predictor = Callable[[str], Sequence[Prediction]]
StabilityCheck = Callable[[GoldSet], list[str]]


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.4f}"


def _print_table(report: Report, gated: Collection[str]) -> None:
    print(
        f"{'tipo':<14}{'support':>8}{'TP':>6}{'FN':>6}{'FP':>6}{'FPdecoy':>9}"
        f"{'precision':>11}{'recall':>9}  gated"
    )
    for type_, m in sorted(report.per_type.items()):
        print(
            f"{type_:<14}{m.support:>8}{m.tp:>6}{m.fn:>6}{m.fp:>6}{m.fp_on_decoys:>9}"
            f"{_fmt(m.precision):>11}{_fmt(m.recall):>9}  {'si' if type_ in gated else 'no'}"
        )
    print(
        f"docs_with_leak (tipi valutati): {report.leak_pct_evaluated:.2f}% - "
        f"(tutti i tipi): {report.leak_pct_all:.2f}% su {report.documents} documenti"
    )


def _print_locations(report: Report, types: Collection[str], verbose: bool) -> None:
    for title, items in (
        ("FN", report.false_negatives),
        ("FP", report.false_positives),
    ):
        shown = [i for i in items if verbose or i.rsplit(":", 1)[1] in types]
        if shown:
            print(f"{title} (doc_id:inizio-fine:tipo), solo posizioni:")
            for item in shown[:200]:
                print(f"  {item}")
            if len(shown) > 200:
                print(f"  ... altri {len(shown) - 200}")


def run(
    argv: Sequence[str],
    predict: Predictor,
    eval_dir: Path,
    types: Collection[str] = RULE_TYPES,
    stability: StabilityCheck | None = None,
) -> int:
    update = "--update-baseline" in argv
    verbose = "--verbose" in argv
    json_path: Path | None = None
    if "--json" in argv:
        json_path = Path(argv[argv.index("--json") + 1])

    gold_path = eval_dir / "gold_entities.json"
    gold = load_gold(gold_path)
    thresholds = load_thresholds(eval_dir / "thresholds.json")
    baseline_path = eval_dir / "baseline.json"
    baseline = load_baseline(baseline_path)
    digest = corpus_digest(gold_path)

    report = evaluate(gold, predict, types)
    _print_table(report, thresholds.gated_types)
    _print_locations(report, thresholds.gated_types, verbose)
    if json_path is not None:
        json_path.write_text(json.dumps(report.to_json(), indent=1) + "\n", encoding="utf-8")

    exit_code = 0
    if stability is not None:
        unstable = stability(gold)
        for doc_id in unstable:
            print(f"Pseudonimi instabili nel documento: {doc_id}")
        if unstable:
            exit_code = 1

    if update:
        if exit_code != 0:
            print("Baseline NON aggiornata: il controllo di stabilita dei pseudonimi e fallito.")
            return 1
        if baseline is not None and baseline.get("corpus_digest") == digest:
            dropped = recall_drops(
                report, baseline, thresholds.recall_tolerance, thresholds.gated_types
            )
            if dropped:
                print(
                    "Baseline NON aggiornata: la recall scende per "
                    + ", ".join(dropped)
                    + ". Abbassarla richiede una modifica manuale motivata nel piano."
                )
                return 1
        elif baseline is not None:
            print("Avviso: il corpus e cambiato, la baseline viene riscritta. Motivarlo nel piano.")
        baseline_path.write_text(
            json.dumps(baseline_from_report(report, digest), indent=1) + "\n", encoding="utf-8"
        )
        print("Baseline aggiornata.")
        return exit_code

    if baseline is None:
        print("Baseline mancante: eseguire con --update-baseline.")
        return 1
    gate = check_gate(report, baseline, thresholds, digest)
    for warning in gate.warnings:
        print(warning)
    for failure in gate.failures:
        print(f"ERRORE: {failure}")
    if gate.failures:
        return 1
    print("Valutazione superata." if exit_code == 0 else "Valutazione fallita.")
    return exit_code

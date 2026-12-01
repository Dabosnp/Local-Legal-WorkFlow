"""Command line of eval-anon. The detector is injected, so this package never imports the rules."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Sequence
from pathlib import Path

from llw_eval_anon.baseline import (
    Thresholds,
    baseline_from_sections,
    check_floors,
    check_gate,
    corpus_digest,
    load_baseline,
    load_threshold_set,
    recall_drops,
    section_from_report,
)
from llw_eval_anon.gold import GoldSet, load_gold
from llw_eval_anon.metrics import Prediction, Report, evaluate

# Types evaluated: the deterministic rules plus the types of the NER model (plan 006).
EVAL_TYPES: tuple[str, ...] = (
    "CF",
    "PIVA",
    "IBAN",
    "RG",
    "TARGA",
    "TELEFONO",
    "EMAIL",
    "DATA_NASCITA",
    "PERSONA",
    "SOCIETA",
    "INDIRIZZO",
)
RULE_TYPES = EVAL_TYPES  # backwards-compatible alias

# "probe" is part of the dev side (plan 006, D4): written independently, open to tuning.
# "holdout" (v1) and "holdout_v2" are non-regression sets (owner decisions of 2026-11-14 and
# 2026-12-01): independent of the tuning, aggregates only. The v2 has no baseline: its floors are
# the aggregate values measured once in fd53026 (per type, recall and precision), set in
# thresholds.json. NF-04 does not change: the v2 measured below its minimums (PERSONA, PIVA) and
# the owner accepted that as a known MVP limit, mitigated by the mandatory preview (F-11).
SETS: tuple[str, ...] = ("dev", "probe", "probe2", "holdout", "holdout_v2")
DEV_SIDE: tuple[str, ...] = ("dev", "probe", "probe2")
NO_BASELINE_SETS: tuple[str, ...] = ("holdout_v2",)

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


def _print_variants(report: Report) -> None:
    print("recall per variante (support, recall):")
    for key, v in sorted(report.per_variant.items()):
        print(f"  {key:<32}{v.support:>6}{_fmt(v.recall):>9}")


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


def _selected_sets(argv: Sequence[str]) -> tuple[str, ...]:
    if "--set" in argv:
        choice = argv[argv.index("--set") + 1]
        if choice in SETS:
            return (choice,)
    return SETS


def run(
    argv: Sequence[str],
    predict: Predictor,
    eval_dir: Path,
    types: Collection[str] = EVAL_TYPES,
    stability: StabilityCheck | None = None,
) -> int:
    update = "--update-baseline" in argv
    verbose = "--verbose" in argv
    json_path: Path | None = None
    if "--json" in argv:
        json_path = Path(argv[argv.index("--json") + 1])

    threshold_set = load_threshold_set(eval_dir / "thresholds.json")
    baseline_path = eval_dir / "baseline.json"
    baseline = load_baseline(baseline_path)
    paths = {
        "dev": eval_dir / "gold_entities.json",
        "probe": eval_dir / "probe" / "probe_entities.json",
        # Second probe set (owner decision of 2026-11-14): dev side, aimed at the weak variants.
        "probe2": eval_dir / "probe2" / "probe2_entities.json",
        "holdout": eval_dir / "holdout_entities.json",
        "holdout_v2": eval_dir / "holdout_v2_entities.json",
    }

    exit_code = 0
    pinned = {
        "holdout": threshold_set.holdout_digest,
        "holdout_v2": threshold_set.holdout_v2_digest,
    }
    for held_out, digest in pinned.items():
        held_path = paths[held_out]
        if held_path.is_file() and digest is not None:
            if corpus_digest(held_path) != digest:
                print("ERRORE: set tenuto da parte modificato")
                return 1
        elif held_path.is_file():
            print(f"ERRORE: digest di {held_out} mancante in thresholds.json")
            return 1

    reports: dict[str, Report] = {}
    sections: dict[str, dict[str, object]] = {}
    gold_by_set: dict[str, GoldSet] = {}
    for name in _selected_sets(argv):
        path = paths[name]
        if not path.is_file():
            continue
        gold = load_gold(path)
        gold_by_set[name] = gold
        thresholds = threshold_set.sets.get(name)
        if thresholds is None:
            thresholds = Thresholds()
        report = evaluate(gold, predict, types)
        reports[name] = report
        print(f"== set {name} ==")
        _print_table(report, thresholds.gated_types)
        _print_variants(report)
        if name in DEV_SIDE:
            # Locations of misses are shown only for the dev side (plan 006: holdout independence).
            _print_locations(report, thresholds.gated_types, verbose)
        sections[name] = section_from_report(report, corpus_digest(path))
    if json_path is not None:
        out = {}
        for name, rep in reports.items():
            data = rep.to_json()
            if name not in DEV_SIDE:
                for key in ("false_negatives", "false_positives", "leaks"):
                    data[key] = []
            out[name] = data
        json_path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")

    if stability is not None:
        for name in DEV_SIDE:
            if name not in gold_by_set:
                continue
            unstable = stability(gold_by_set[name])
            for doc_id in unstable:
                print(f"Pseudonimi instabili nel documento: {doc_id}")
            if unstable:
                exit_code = 1

    if update:
        if exit_code != 0:
            print("Baseline NON aggiornata: il controllo di stabilita dei pseudonimi e fallito.")
            return 1
        merged: dict[str, dict[str, object]] = {k: dict(v) for k, v in (baseline or {}).items()}
        for name, section in sections.items():
            old = (baseline or {}).get(name)
            if old is not None and old.get("corpus_digest") == section["corpus_digest"]:
                dropped = recall_drops(
                    reports[name],
                    old,
                    threshold_set.sets.get(name, Thresholds()),
                    threshold_set.sets.get(name, Thresholds()).gated_types,
                )
                if dropped:
                    print(
                        f"Baseline NON aggiornata ({name}): la recall scende per "
                        + ", ".join(dropped)
                        + ". Abbassarla richiede una modifica manuale motivata nel piano."
                    )
                    return 1
            elif old is not None:
                print(f"Avviso: il corpus {name} e cambiato, la baseline viene riscritta.")
            merged[name] = section
        baseline_path.write_text(
            json.dumps(baseline_from_sections(merged), indent=1) + "\n",
            encoding="utf-8",
        )
        print("Baseline aggiornata.")
        return exit_code

    if baseline is None:
        print("Baseline mancante: eseguire con --update-baseline.")
        return 1
    failed = False
    for name, report in reports.items():
        base_section = baseline.get(name)
        if base_section is None and name in NO_BASELINE_SETS:
            for failure in check_floors(report, threshold_set.sets.get(name, Thresholds())):
                print(f"ERRORE [{name}]: {failure}")
                failed = True
            continue
        if base_section is None:
            print(f"Baseline mancante per il set {name}: eseguire con --update-baseline.")
            return 1
        gate = check_gate(
            report,
            base_section,
            threshold_set.sets.get(name, Thresholds()),
            sections[name]["corpus_digest"],  # type: ignore[arg-type]
        )
        for warning in gate.warnings:
            print(f"[{name}] {warning}")
        for failure in gate.failures:
            print(f"ERRORE [{name}]: {failure}")
        failed = failed or bool(gate.failures)
    if failed:
        return 1
    print("Valutazione superata." if exit_code == 0 else "Valutazione fallita.")
    return exit_code

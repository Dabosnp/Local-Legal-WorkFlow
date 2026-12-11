"""Private measurement tools for the studio PC (plan 010, step 12; D14, D15, D16, D20).

``eval-private`` runs the questions of a private gold file (CSV, outside the repository) through
the same practice resolution and retrieval as ``archivio-locale`` and prints **only** counts and
aggregate metrics: never an id, a question, a name or a path (INV-5, INV-7). The per-question
detail goes to the private results folder only. ``eval-private-anon`` measures the recall of the
anonymizer on text excerpts with known values. The index is opened for reading (INV-10).
"""

import argparse
import asyncio
import csv
import json
import re
import sys
import time
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Final

import httpx

from llw_core.errors import CoreError
from llw_core.rag.citations import CitationFilter, SourceRef
from llw_core.rag.query_filters import parse_question
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope, RetrievedPassage
from llw_core.rag.service import RetrievalProvider

PARTS: Final = ("taratura", "verifica")
COLUMNS: Final = ("id", "parte", "domanda", "pratica_attesa", "documenti_attesi", "ha_risposta")
AMBIGUOUS_WORD: Final = "ambigua"
TOP_DOCS: Final = 5
ANON_TYPES: Final = (
    "CF", "PIVA", "IBAN", "RG", "TARGA", "TELEFONO", "EMAIL", "DATA_NASCITA", "PERSONA",
    "SOCIETA", "INDIRIZZO",
)  # fmt: skip
_SPACES = re.compile(r"\s+")
_PRACTICE_SOURCES = ("explicit", "question", "history", "choice")


class PrivateEvalError(Exception):
    """A fixed, content-free message: a line number and a reason code, never the data."""


def norm_path(value: str) -> str:
    """Comparable form of a relative path: NFC, forward slashes, no outer slashes or spaces."""
    text = unicodedata.normalize("NFC", value.replace("\\", "/")).strip()
    return text.strip("/")


def norm_text(value: str) -> str:
    """Accent-free, lower-case, single-spaced form for the anonymizer comparison."""
    decomposed = unicodedata.normalize("NFKD", value)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _SPACES.sub(" ", plain.casefold()).strip()


# --- gold file ------------------------------------------------------------------------------


@dataclass(frozen=True)
class GoldRow:
    line: int
    id: str = field(repr=False)
    part: str
    question: str = field(repr=False)
    practice: str = field(repr=False)  # "" none, "ambigua", or a relative path
    documents: tuple[str, ...] = field(repr=False)
    answerable: bool


def _read_rows(path: Path, columns: Sequence[str]) -> list[tuple[int, dict[str, str]]]:
    try:
        raw = path.read_bytes()
    except OSError:
        raise PrivateEvalError("file non leggibile") from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PrivateEvalError("riga 1: codifica non UTF-8") from None
    reader = csv.reader(text.splitlines(), delimiter=";")
    rows = list(reader)
    if not rows:
        raise PrivateEvalError("file vuoto")
    header = [h.strip().lower() for h in rows[0]]
    if header[: len(columns)] != list(columns):
        raise PrivateEvalError("riga 1: colonne mancanti o in ordine diverso")
    out: list[tuple[int, dict[str, str]]] = []
    for number, cells in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(cells) != len(columns):
            raise PrivateEvalError(f"riga {number}: numero di colonne errato")
        out.append((number, dict(zip(columns, (c.strip() for c in cells), strict=True))))
    return out


def load_gold(path: Path) -> list[GoldRow]:
    """Read ``domande.csv`` (UTF-8 with or without BOM, ``;`` separator)."""
    rows: list[GoldRow] = []
    seen: set[str] = set()
    for number, cells in _read_rows(path, COLUMNS):
        if not cells["id"] or cells["id"] in seen:
            raise PrivateEvalError(f"riga {number}: id mancante o ripetuto")
        seen.add(cells["id"])
        if cells["parte"].lower() not in PARTS:
            raise PrivateEvalError(f"riga {number}: parte non valida")
        if not cells["domanda"]:
            raise PrivateEvalError(f"riga {number}: domanda vuota")
        answer = cells["ha_risposta"].lower()
        if answer not in ("si", "no"):
            raise PrivateEvalError(f"riga {number}: ha_risposta non valida")
        documents = tuple(norm_path(d) for d in cells["documenti_attesi"].split("|") if d.strip())
        if answer == "si" and not documents:
            raise PrivateEvalError(f"riga {number}: documenti attesi mancanti")
        practice = cells["pratica_attesa"]
        practice = AMBIGUOUS_WORD if practice.lower() == AMBIGUOUS_WORD else norm_path(practice)
        rows.append(
            GoldRow(
                number,
                cells["id"],
                cells["parte"].lower(),
                cells["domanda"],
                practice,
                documents,
                answer == "si",
            )  # fmt: skip
        )
    if not rows:
        raise PrivateEvalError("nessuna domanda")
    return rows


# --- one question ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuestionOutcome:
    row: GoldRow = field(repr=False)
    outcome: str  # ok | not_found | practice_choice | error
    practice_source: str
    practice_path: str = field(repr=False)  # "" when no practice is established
    doc_paths: tuple[str, ...] = field(repr=False)  # distinct documents in rank order
    retrieval_ms: int = 0
    relevance_path: str = "none"
    cited_labels: tuple[str, ...] = ()
    cited_valid: int = 0
    cited_docs: tuple[str, ...] = field(default=(), repr=False)
    generated: bool = False


Generator = Callable[[str, list[RetrievedPassage]], Awaitable[str]]


def _distinct_docs(passages: Sequence[RetrievedPassage]) -> tuple[str, ...]:
    seen: list[str] = []
    for p in passages:
        path = norm_path(p.rel_path)
        if path not in seen:
            seen.append(path)
    return tuple(seen)


async def evaluate_question(
    row: GoldRow, retrieval: RetrievalProvider, generate: Generator | None
) -> QuestionOutcome:
    """Same path as ``archivio-locale``: practice, scope, retrieval, optional answer."""
    from llw_core.rag.practice_state import resolve

    parsed = parse_question(row.question)
    try:
        context = await retrieval.practice_context()
    except Exception:  # noqa: BLE001 - any failure is only an outcome, never a message
        return QuestionOutcome(row, "error", "none", "", ())
    resolution = resolve([], parsed, context.matcher)
    node = resolution.node
    path = norm_path(node.path) if node is not None else ""
    if resolution.source in ("ambiguous", "too_many") or not parsed.question:
        return QuestionOutcome(row, "practice_choice", resolution.source, path, ())
    scope = RetrievalScope(
        rel_prefix=node.path if node is not None else None,
        practice_terms=resolution.terms,
        established=node is not None,
        file_matcher=context.files,
    )
    try:
        result: RetrievalResult = await retrieval.retrieve(
            None, parsed.question, parsed.filters, scope
        )
    except Exception:  # noqa: BLE001
        return QuestionOutcome(row, "error", resolution.source, path, ())
    if result.outcome != "ok" or not result.passages:
        return QuestionOutcome(
            row, "not_found", resolution.source, path, (), result.retrieval_ms,
            result.relevance_path,
        )  # fmt: skip
    base = QuestionOutcome(
        row, "ok", resolution.source, path, _distinct_docs(result.passages), result.retrieval_ms,
        result.relevance_path,
    )  # fmt: skip
    if generate is None:
        return base
    try:
        text = await generate(parsed.question, result.passages)
    except Exception:  # noqa: BLE001
        return base
    verified = CitationFilter({p.label: SourceRef.from_passage(p) for p in result.passages})
    verified.feed(text)
    verified.finish()
    by_label = {p.label: p for p in result.passages}
    labels = tuple(verified.shown_labels)
    valid = sum(label in by_label for label in labels)
    cited = tuple(norm_path(by_label[label].rel_path) for label in labels if label in by_label)
    return QuestionOutcome(
        row, "ok", resolution.source, path, base.doc_paths, base.retrieval_ms, base.relevance_path,
        labels, valid, cited, True,
    )  # fmt: skip


# --- metrics --------------------------------------------------------------------------------


def _ratio(hits: int, total: int) -> float | None:
    return round(hits / total, 4) if total else None


def _percentile(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * q))]


def _rank(outcome: QuestionOutcome) -> int | None:
    expected = set(outcome.row.documents)
    for rank, path in enumerate(outcome.doc_paths, start=1):
        if path in expected:
            return rank
    return None


def _practice_correct(o: QuestionOutcome) -> bool:
    expected = o.row.practice
    if expected == AMBIGUOUS_WORD:
        return o.practice_source in ("ambiguous", "too_many")
    if not expected:
        return o.practice_path == "" and o.practice_source not in ("ambiguous", "too_many")
    return o.practice_path == expected and o.practice_source in _PRACTICE_SOURCES


def summarise(outcomes: Sequence[QuestionOutcome]) -> dict[str, Any]:
    """Counts and metrics of one part; ``None`` where the denominator is zero."""
    answerable = [o for o in outcomes if o.row.answerable]
    unanswerable = [o for o in outcomes if not o.row.answerable]
    ranks = [_rank(o) for o in answerable]
    generated = [o for o in outcomes if o.generated]
    shown = sum(len(o.cited_labels) for o in generated)
    gen_answerable = [o for o in generated if o.row.answerable]
    wrong = sum(o.practice_path != "" and not _practice_correct(o) for o in outcomes)
    summary: dict[str, Any] = {
        "questions": len(outcomes),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "errors": sum(o.outcome == "error" for o in outcomes),
        "practice_choices": sum(o.outcome == "practice_choice" for o in outcomes),
        "doc_recall_at_5": _ratio(sum(r is not None and r <= TOP_DOCS for r in ranks), len(ranks)),
        "mrr": round(sum(1 / r for r in ranks if r) / len(ranks), 4) if ranks else None,
        "practice_accuracy": _ratio(sum(_practice_correct(o) for o in outcomes), len(outcomes)),
        "practice_wrong_restriction": wrong,
        "not_found_accuracy": _ratio(
            sum(o.outcome == "not_found" for o in unanswerable), len(unanswerable)
        ),
        "false_not_found_rate": _ratio(
            sum(o.outcome == "not_found" for o in answerable), len(answerable)
        ),
    }
    if generated:
        summary["citation_validity"] = (
            round(sum(o.cited_valid for o in generated) / shown, 4) if shown else 1.0
        )
        summary["answer_has_citation"] = _ratio(
            sum(bool(o.cited_labels) for o in generated), len(generated)
        )
        summary["citation_accuracy"] = _ratio(
            sum(any(d in o.row.documents for d in o.cited_docs) for o in gen_answerable),
            len(gen_answerable),
        )
    times = [o.retrieval_ms for o in outcomes if o.outcome in ("ok", "not_found")]
    summary["retrieval_ms_p50"] = _percentile(times, 0.5)
    summary["retrieval_ms_p95"] = _percentile(times, 0.95)
    paths: dict[str, int] = {}
    for o in outcomes:
        if o.outcome in ("ok", "not_found"):
            paths[o.relevance_path] = paths.get(o.relevance_path, 0) + 1
    summary["relevance_paths"] = dict(sorted(paths.items()))
    return summary


def format_report(by_part: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Lines for stdout: part name, counts and metrics, nothing else."""
    lines: list[str] = []
    for part in PARTS:
        data = by_part.get(part)
        if data is None:
            continue
        pairs = []
        for key, value in data.items():
            if key == "relevance_paths":
                value = ",".join(f"{k}:{v}" for k, v in value.items()) or "-"
            pairs.append(f"{key}={'-' if value is None else value}")
        lines.append(f"{part}: " + " ".join(pairs))
    return lines


def detail_record(outcome: QuestionOutcome) -> dict[str, Any]:
    """Per-question detail for the private results file (id and enumerated outcomes only)."""
    rank = _rank(outcome)
    return {
        "id": outcome.row.id,
        "part": outcome.row.part,
        "outcome": outcome.outcome,
        "practice_source": outcome.practice_source,
        "practice_correct": _practice_correct(outcome),
        "practice_path": outcome.practice_path,
        "doc_rank": rank,
        "relevance_path": outcome.relevance_path,
        "retrieval_ms": outcome.retrieval_ms,
        "citations_shown": len(outcome.cited_labels),
        "citations_valid": outcome.cited_valid,
    }


def write_details(results_dir: Path, outcomes: Sequence[QuestionOutcome], summary: Any) -> Path:
    """The detail goes only under the private ``risultati`` folder."""
    target = results_dir / f"risultati-{date.today().isoformat()}.json"
    body = {"summary": summary, "questions": [detail_record(o) for o in outcomes]}
    target.write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
    return target


async def run_questions(
    rows: Sequence[GoldRow], retrieval: RetrievalProvider, generate: Generator | None
) -> list[QuestionOutcome]:
    return [await evaluate_question(r, retrieval, generate) for r in rows]


# --- anonymizer recall ----------------------------------------------------------------------


@dataclass(frozen=True)
class AnonValue:
    line: int
    file: str = field(repr=False)
    value: str = field(repr=False)
    kind: str


def load_anon_values(path: Path, folder: Path) -> list[AnonValue]:
    values: list[AnonValue] = []
    for number, cells in _read_rows(path, ("file", "valore", "tipo")):
        name = cells["file"]
        if not name or "/" in name or "\\" in name or name.startswith(".") or not cells["valore"]:
            raise PrivateEvalError(f"riga {number}: file o valore non validi")
        if not (folder / name).is_file():
            raise PrivateEvalError(f"riga {number}: estratto non trovato")
        values.append(AnonValue(number, name, cells["valore"], cells["tipo"].upper()))
    if not values:
        raise PrivateEvalError("nessun valore")
    return values


def value_remains(value: str, text: str) -> bool:
    """True when the value is still in the text (normalised, whole words)."""
    needle = norm_text(value)
    if not needle:
        return False
    return re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", norm_text(text)) is not None


Analyzer = Callable[[str], Awaitable[str | None]]


async def measure_anon(
    folder: Path, values: Sequence[AnonValue], analyze: Analyzer
) -> dict[str, Any]:
    """Recall per value type; a text the anonymizer blocks is counted, not measured."""
    totals: dict[str, int] = {}
    left: dict[str, int] = {}
    blocked = 0
    files = sorted({v.file for v in values})
    for name in files:
        text = (folder / name).read_text(encoding="utf-8-sig")
        result = await analyze(text)
        if result is None:
            blocked += 1
            continue
        for v in (x for x in values if x.file == name):
            kind = v.kind if v.kind in ANON_TYPES else "ALTRO"
            totals[kind] = totals.get(kind, 0) + 1
            if value_remains(v.value, result):
                left[kind] = left.get(kind, 0) + 1
    per_type = {
        k: {"values": n, "left": left.get(k, 0), "recall": round(1 - left.get(k, 0) / n, 4)}
        for k, n in sorted(totals.items())
    }
    all_n = sum(totals.values())
    all_left = sum(left.values())
    return {
        "documents": len(files),
        "blocked": blocked,
        "values": all_n,
        "left": all_left,
        "recall": round(1 - all_left / all_n, 4) if all_n else None,
        "per_type": per_type,
    }


def format_anon_report(summary: Mapping[str, Any]) -> list[str]:
    recall = summary["recall"]
    lines = [
        f"documents={summary['documents']} blocked={summary['blocked']} values={summary['values']} "
        f"left={summary['left']} recall={'-' if recall is None else recall}"
    ]
    for kind, d in summary["per_type"].items():
        lines.append(f"{kind}: values={d['values']} left={d['left']} recall={d['recall']}")
    return lines


# --- command line ---------------------------------------------------------------------------

PRIVATE_DIR = Path("/private")


def _make_generator(client: httpx.AsyncClient, model: str, ollama_url: str) -> Generator:
    from llw_core.rag.archive_prompt import (
        ARCHIVE_SYSTEM_PROMPT,
        QUESTION_REMINDER,
        build_context_message,
    )

    async def generate(question: str, passages: list[RetrievedPassage]) -> str:
        messages = [
            {"role": "system", "content": ARCHIVE_SYSTEM_PROMPT},
            {"role": "system", "content": build_context_message(passages)},
            {"role": "user", "content": question + QUESTION_REMINDER},
        ]
        payload = {
            "model": model, "messages": messages, "stream": False, "think": False,
            "options": {"temperature": 0, "seed": 42},
        }  # fmt: skip
        response = await client.post(f"{ollama_url}/api/chat", json=payload, timeout=600)
        response.raise_for_status()
        return str(response.json()["message"]["content"])

    return generate


async def _main_retrieval(args: argparse.Namespace) -> int:
    import os

    from llw_core.rag.service import LazyRetrieval
    from llw_core.rag.settings import RagSettings

    try:
        rows = load_gold(PRIVATE_DIR / "domande.csv")
    except PrivateEvalError as exc:
        print(f"domande.csv: {exc}")
        return 1
    parts = [p for p in args.parts.split(",") if p in PARTS]
    if not parts:
        print("parte non valida")
        return 1
    settings = RagSettings()
    model = os.environ.get("LOCAL_MODEL", "")
    if args.generate and not model:
        print("LOCAL_MODEL non impostato: generazione non possibile")
        return 1

    def factory(timeout: float | httpx.Timeout) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout)

    retrieval = LazyRetrieval(settings, factory)
    try:
        async with httpx.AsyncClient() as client:
            generate = (
                _make_generator(client, model, settings.ollama_url) if args.generate else None
            )
            selected = [r for r in rows if r.part in parts]
            outcomes = await run_questions(selected, retrieval, generate)
    finally:
        await retrieval.aclose()
    by_part = {p: summarise([o for o in outcomes if o.row.part == p]) for p in parts}
    for line in format_report(by_part):
        print(line)
    print(
        f"relevance_min_coverage={settings.relevance_min_coverage} "
        f"relevance_threshold={settings.relevance_min_similarity}"
    )
    results = PRIVATE_DIR / "risultati"
    try:
        write_details(results, outcomes, by_part)
    except OSError:
        print("dettaglio non scritto")
        return 1
    return 0


async def _main_anon(_args: argparse.Namespace) -> int:
    import os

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
        target = PRIVATE_DIR / "risultati" / f"anon-{date.today().isoformat()}.json"
        target.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    except OSError:
        print("dettaglio non scritto")
        return 1
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    retrieval = sub.add_parser("retrieval")
    retrieval.add_argument("--parts", default="taratura,verifica")
    retrieval.add_argument("--generate", action="store_true")
    sub.add_parser("anon")
    args = parser.parse_args(argv)
    from llw_core.rag.quiet_logs import silence_third_party

    silence_third_party()
    started = time.monotonic()
    try:
        code = asyncio.run(
            _main_retrieval(args) if args.command == "retrieval" else _main_anon(args)
        )
    except (CoreError, OSError, ValueError):
        print("misura non riuscita")
        return 1
    print(f"durata_s={round(time.monotonic() - started, 1)}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

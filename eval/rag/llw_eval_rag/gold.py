"""Schema of the gold set (plan 008, step 3, D7): questions with the expected passage."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

KINDS = ("answerable", "unanswerable")
CATEGORIES = ("parafrasi", "filtro", "numero", "quasi_pertinente")  # gold set v2 (plan 009, D18)
FILTER_KEYS = ("cliente", "fascicolo")
AMBIGUOUS = "ambiguous"  # gold set v3 (plan 010): the practice is not unique


def _validate_v2(q: dict[str, Any], qid: str) -> list[str]:
    problems: list[str] = []
    category = q.get("category")
    if category not in CATEGORIES:
        problems.append(f"{qid}: category non valida")
    filters = q.get("filters")
    if filters is not None:
        if not isinstance(filters, dict) or not filters:
            problems.append(f"{qid}: filters non valido")
        else:
            for key, value in filters.items():
                if key not in FILTER_KEYS or not isinstance(value, str) or not value.strip():
                    problems.append(f"{qid}: filtro non ammesso")
    if (category == "filtro") != (filters is not None):
        problems.append(f"{qid}: filters solo nella categoria filtro")
    if (category == "quasi_pertinente") != (q.get("kind") == "unanswerable"):
        problems.append(f"{qid}: quasi_pertinente e unanswerable vanno insieme")
    return problems


def _validate_v3(q: dict[str, Any], qid: str, manifest_paths: Collection[str]) -> list[str]:
    problems: list[str] = []
    if q.get("category") != "pratica":
        problems.append(f"{qid}: category non valida")
    if "expected_practice" not in q:
        problems.append(f"{qid}: expected_practice mancante")
        return problems
    practice = q["expected_practice"]
    if practice is not None and practice != AMBIGUOUS:
        if not isinstance(practice, str) or not any(
            str(p).startswith(practice + "/") for p in manifest_paths
        ):
            problems.append(f"{qid}: pratica non nel manifest")
    if (practice in (None, AMBIGUOUS)) != (q.get("kind") == "unanswerable"):
        problems.append(f"{qid}: pratica assente o ambigua e unanswerable vanno insieme")
    return problems


def validate(
    data: dict[str, Any], manifest_paths: Collection[str], v2: bool = False, v3: bool = False
) -> list[str]:
    """Return the list of problems (ids only, never the text) of a gold file."""
    problems: list[str] = []
    for index, q in enumerate(data.get("questions", [])):
        qid = str(q.get("id", f"#{index}"))
        if not q.get("id") or not q.get("question"):
            problems.append(f"{qid}: id o question mancanti")
        if v3:
            problems.extend(_validate_v3(q, qid, manifest_paths))
        elif v2:
            problems.extend(_validate_v2(q, qid))
        elif "category" in q or "filters" in q:
            problems.append(f"{qid}: campi del gold v2 in un file v1")
        kind = q.get("kind")
        if kind not in KINDS:
            problems.append(f"{qid}: kind non valido")
            continue
        expected = q.get("expected", [])
        if kind == "unanswerable":
            if expected:
                problems.append(f"{qid}: unanswerable con expected")
            continue
        if not expected:
            problems.append(f"{qid}: answerable senza expected")
        for e in expected:
            if e.get("path") not in manifest_paths:
                problems.append(f"{qid}: path non nel manifest")
            if not e.get("snippet"):
                problems.append(f"{qid}: snippet mancante")
            has_page = e.get("page") is not None
            has_section = e.get("section") is not None and e.get("paragraph") is not None
            if has_page == has_section:
                problems.append(f"{qid}: serve page oppure section e paragraph")
    return problems

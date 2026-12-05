"""Schema of the gold set (plan 008, step 3, D7): questions with the expected passage."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

KINDS = ("answerable", "unanswerable")


def validate(data: dict[str, Any], manifest_paths: Collection[str]) -> list[str]:
    """Return the list of problems (ids only, never the text) of a gold file."""
    problems: list[str] = []
    for index, q in enumerate(data.get("questions", [])):
        qid = str(q.get("id", f"#{index}"))
        if not q.get("id") or not q.get("question"):
            problems.append(f"{qid}: id o question mancanti")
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
            has_section = (
                e.get("section") is not None and e.get("paragraph") is not None
            )
            if has_page == has_section:
                problems.append(f"{qid}: serve page oppure section e paragraph")
    return problems

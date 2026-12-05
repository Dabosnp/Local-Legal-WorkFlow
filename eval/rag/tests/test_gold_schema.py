"""Gold set (plan 008, step 3): schema, split and snippets present in the generated sources."""

import json
from pathlib import Path
from typing import Any

import pytest
from llw_eval_rag import generator, gold, metrics

BASE = Path(__file__).resolve().parents[1]


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((BASE / name).read_text(encoding="utf-8"))
    return data


@pytest.fixture(scope="module")
def sets() -> dict[str, dict[str, Any]]:
    return {
        "dev": load("gold_questions.json"),
        "holdout": load("holdout_questions.json"),
    }


def test_schema_ok(sets: dict[str, dict[str, Any]]) -> None:
    manifest = load("corpus.manifest.json")
    paths = {e["path"] for e in manifest["files"]}
    for data in sets.values():
        assert gold.validate(data, paths) == []


def test_sizes_and_unanswerable_share(sets: dict[str, dict[str, Any]]) -> None:
    questions = [q for d in sets.values() for q in d["questions"]]
    assert 50 <= len(questions) <= 100
    unanswerable = sum(q["kind"] == "unanswerable" for q in questions)
    assert unanswerable / len(questions) >= 0.15
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids))


def test_holdout_and_dev_do_not_share_documents(
    sets: dict[str, dict[str, Any]],
) -> None:
    def docs(data: dict[str, Any]) -> set[str]:
        return {e["path"] for q in data["questions"] for e in q["expected"]}

    assert not docs(sets["dev"]) & docs(sets["holdout"])


def test_snippets_exist_in_generated_sources(
    sets: dict[str, dict[str, Any]], corpus: generator.Corpus
) -> None:
    for data in sets.values():
        for q in data["questions"]:
            for e in q["expected"]:
                source = corpus.sources[e["path"]]
                if e["page"] is not None:
                    text = metrics.normalize(source[e["page"] - 1])
                else:
                    paragraphs = {p: (s, t) for s, p, t in source}
                    section, text = paragraphs[e["paragraph"]]
                    assert section == e["section"]
                    text = metrics.normalize(text)
                assert metrics.normalize(e["snippet"]) in text


def test_validate_catches_errors() -> None:
    bad = {
        "questions": [
            {"id": "x", "question": "q", "kind": "answerable", "expected": []}
        ]
    }
    assert gold.validate(bad, {"a.pdf"})
    bad2 = {"questions": [{"id": "y", "question": "q", "kind": "answerable",
            "expected": [{"path": "zz.pdf", "page": 1, "section": None, "paragraph": None,
                          "snippet": "s"}]}]}  # fmt: skip
    assert gold.validate(bad2, {"a.pdf"})
    bad3 = {
        "questions": [
            {"id": "z", "question": "q", "kind": "unanswerable", "expected": []}
        ]
    }
    assert gold.validate(bad3, {"a.pdf"}) == []

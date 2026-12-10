"""Gold set (plan 008, step 3): schema, split and snippets present in the generated sources."""

import hashlib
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
    bad = {"questions": [{"id": "x", "question": "q", "kind": "answerable", "expected": []}]}
    assert gold.validate(bad, {"a.pdf"})
    bad2 = {"questions": [{"id": "y", "question": "q", "kind": "answerable",
            "expected": [{"path": "zz.pdf", "page": 1, "section": None, "paragraph": None,
                          "snippet": "s"}]}]}  # fmt: skip
    assert gold.validate(bad2, {"a.pdf"})
    bad3 = {"questions": [{"id": "z", "question": "q", "kind": "unanswerable", "expected": []}]}
    assert gold.validate(bad3, {"a.pdf"}) == []


# --- gold set v2 (plan 009, step 14, D18) --------------------------------------------------------

V1_SHA256 = {  # of the canonical (LF) bytes: v1 only gets additions next to it, never changes
    "gold_questions.json": "5756799bd3da18090e77037486e7e81d35bc856f1f9421a90175816832b5ecba",
    "holdout_questions.json": "f99424ddd4884ad36eb3952b22dd67b4f76445e0f9e482a23fabb25cdacfa7f9",
}


@pytest.fixture(scope="module")
def sets_v2() -> dict[str, dict[str, Any]]:
    return {"dev": load("gold_questions_v2.json"), "holdout": load("holdout_questions_v2.json")}


def test_v1_files_are_unchanged() -> None:
    for name, expected in V1_SHA256.items():
        raw = (BASE / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == expected, name


def test_v2_schema_ok(sets_v2: dict[str, dict[str, Any]]) -> None:
    paths = {e["path"] for e in load("corpus.manifest.json")["files"]}
    for data in sets_v2.values():
        assert gold.validate(data, paths, v2=True) == []


def test_v2_shapes_and_unanswerable_share(sets_v2: dict[str, dict[str, Any]]) -> None:
    questions = [q for d in sets_v2.values() for q in d["questions"]]
    assert {q["category"] for q in questions} == set(gold.CATEGORIES)
    assert sum(q["kind"] == "unanswerable" for q in questions) / len(questions) >= 0.20
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids))
    v1_ids = {q["id"] for d in (load("gold_questions.json"), load("holdout_questions.json")) for q in d["questions"]}  # noqa: E501
    assert not set(ids) & v1_ids


def test_v2_dev_and_holdout_share_no_expected_document(
    sets_v2: dict[str, dict[str, Any]],
) -> None:
    def docs(data: dict[str, Any]) -> set[str]:
        return {e["path"] for q in data["questions"] for e in q["expected"]}

    assert not docs(sets_v2["dev"]) & docs(sets_v2["holdout"])


def test_v2_snippets_exist_in_generated_sources(
    sets_v2: dict[str, dict[str, Any]], corpus: generator.Corpus
) -> None:
    for data in sets_v2.values():
        for q in data["questions"]:
            for e in q["expected"]:
                source = corpus.sources[e["path"]]
                if e["page"] is not None:
                    text = metrics.normalize(source[e["page"] - 1])
                else:
                    paragraphs = {p: (s, t) for s, p, t in source}
                    text = metrics.normalize(paragraphs[e["paragraph"]][1])
                assert metrics.normalize(e["snippet"]) in text


def test_v2_is_what_the_generator_produces(
    sets_v2: dict[str, dict[str, Any]], corpus: generator.Corpus
) -> None:
    for split, data in sets_v2.items():
        assert generator.dump_json(corpus.gold_v2[split]) == generator.dump_json(data)


def test_v2_filter_values_select_the_expected_document(
    sets_v2: dict[str, dict[str, Any]],
) -> None:
    for data in sets_v2.values():
        for q in data["questions"]:
            for key, value in q.get("filters", {}).items():
                path = q["expected"][0]["path"].lower()
                assert value.lower() in path.split("/")[0 if key == "cliente" else 1]


def test_validate_v2_catches_errors() -> None:
    base = {"id": "x", "question": "q", "kind": "unanswerable", "expected": []}
    assert gold.validate({"questions": [base]}, set(), v2=True)  # no category
    bad = {**base, "category": "filtro", "filters": {"data": "x"}}
    assert gold.validate({"questions": [bad]}, set(), v2=True)
    near = {**base, "category": "quasi_pertinente"}
    assert gold.validate({"questions": [near]}, set(), v2=True) == []
    assert gold.validate({"questions": [{**base, "category": "numero"}]}, set(), v2=True)
    assert gold.validate({"questions": [near]}, set())  # v2 fields in a v1 file

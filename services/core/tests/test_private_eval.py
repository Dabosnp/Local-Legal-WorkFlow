"""Private retrieval measurement on synthetic data (plan 010, step 12; D14, D16, INV-5, INV-7)."""

import asyncio
import json
from collections.abc import Coroutine, Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from llw_core.auth import UserContext
from llw_core.rag.catalog import FolderCatalog
from llw_core.rag.practice import PracticeMatcher
from llw_core.rag.private_eval import (
    GoldRow,
    PrivateEvalError,
    QuestionOutcome,
    evaluate_question,
    format_report,
    load_gold,
    run_questions,
    summarise,
    write_details,
)
from llw_core.rag.relevance import FileNameMatcher
from llw_core.rag.retrieve import RetrievalResult, RetrievalScope, RetrievedPassage
from llw_core.rag.service import PracticeContext

HEADER = "id;parte;domanda;pratica_attesa;documenti_attesi;ha_risposta\n"
PATHS = [
    (1, "Alfa Uno/Contratti/locazione.pdf"),
    (2, "Beta Due/Atti/citazione.pdf"),
    (3, "Beta Tre/Atti/memoria.pdf"),
]


def write_gold(tmp_path: Path, body: str, bom: bool = False) -> Path:
    path = tmp_path / "domande.csv"
    path.write_bytes((("\ufeff" if bom else "") + HEADER + body).encode("utf-8"))
    return path


def passage(label: str, rel_path: str, text: str = "testo") -> RetrievedPassage:
    return RetrievedPassage(
        label, f"c-{label}", 1, rel_path, "pdf", 1, 1, None, None, None, "", text
    )


class FakeRetrieval:
    def __init__(self, result: RetrievalResult) -> None:
        catalog = FolderCatalog.from_paths(PATHS)
        self._context = PracticeContext(PracticeMatcher(catalog), FileNameMatcher(catalog))
        self._result = result
        self.scopes: list[RetrievalScope | None] = []

    async def practice_context(self) -> PracticeContext:
        return self._context

    async def retrieve(
        self,
        user: UserContext | None,
        question: str,
        filters: Mapping[str, str],
        scope: RetrievalScope | None = None,
    ) -> RetrievalResult:
        self.scopes.append(scope)
        return self._result


def row(**kw: object) -> GoldRow:
    base: dict[str, object] = {
        "line": 2, "id": "q1", "part": "taratura", "question": "canone locazione Alfa Uno",
        "practice": "", "documents": ("Alfa Uno/Contratti/locazione.pdf",), "answerable": True,
    }  # fmt: skip
    base.update(kw)
    return GoldRow(**base)  # type: ignore[arg-type]


# --- gold file ---------------------------------------------------------------------------------


@pytest.mark.parametrize("bom", [False, True])
def test_gold_is_read_with_or_without_bom(tmp_path: Path, bom: bool) -> None:
    body = (
        "a1;taratura;canone?;Alfa Uno;Alfa Uno\\Contratti\\locazione.pdf|Beta Due/x.pdf;si\n"
        "a2;verifica;altro;ambigua;;no\n\n"
    )
    rows = load_gold(write_gold(tmp_path, body, bom))
    assert [r.part for r in rows] == ["taratura", "verifica"]
    assert rows[0].documents == ("Alfa Uno/Contratti/locazione.pdf", "Beta Due/x.pdf")
    assert rows[0].answerable and not rows[1].answerable and rows[1].practice == "ambigua"


@pytest.mark.parametrize(
    ("body", "line"),
    [
        ("a1;taratura;d;;x.pdf;si\na2;prova;d;;x.pdf;si\n", 3),
        ("a1;taratura;;;x.pdf;si\n", 2),
        ("a1;taratura;d;;x.pdf;forse\n", 2),
        ("a1;taratura;d;;;si\n", 2),
        ("a1;taratura;d;;x.pdf;si\na1;taratura;d;;x.pdf;si\n", 3),
        ("a1;taratura;d;x.pdf;si\n", 2),
    ],
)
def test_invalid_rows_name_the_line_never_the_content(tmp_path: Path, body: str, line: int) -> None:
    marker = f"MARKER-PII-{uuid4()}"
    path = write_gold(tmp_path, body.replace("d;", f"{marker};", 1) if "d;" in body else body)
    with pytest.raises(PrivateEvalError) as err:
        load_gold(path)
    if marker in str(err.value):
        pytest.fail("il messaggio contiene il contenuto della riga")
    assert str(err.value).startswith(f"riga {line}:")


def test_header_and_encoding_errors_are_fixed_messages(tmp_path: Path) -> None:
    bad = tmp_path / "domande.csv"
    bad.write_text("x;y\n", encoding="utf-8")
    with pytest.raises(PrivateEvalError, match="riga 1"):
        load_gold(bad)
    bad.write_bytes(HEADER.encode() + b"a;taratura;\xff\xfe;;x;si\n")
    with pytest.raises(PrivateEvalError, match="UTF-8"):
        load_gold(bad)
    with pytest.raises(PrivateEvalError):
        load_gold(tmp_path / "missing.csv")


# --- one question ------------------------------------------------------------------------------


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def test_named_practice_scopes_the_search_and_ranks_documents() -> None:
    result = RetrievalResult(
        "ok", [passage("S1", "Beta Due/Atti/citazione.pdf"),
               passage("S2", "Alfa Uno/Contratti/locazione.pdf")], 2, 2, 7, "coverage",
    )  # fmt: skip
    fake = FakeRetrieval(result)
    out = run(evaluate_question(row(practice="Alfa Uno"), fake, None))
    scope = fake.scopes[0]
    assert scope is not None and scope.rel_prefix == "Alfa Uno"
    assert out.practice_source == "question" and out.practice_path == "Alfa Uno"
    assert out.doc_paths[1] == "Alfa Uno/Contratti/locazione.pdf"
    summary = summarise([out])
    assert summary["doc_recall_at_5"] == 1.0 and summary["mrr"] == 0.5
    assert summary["practice_accuracy"] == 1.0 and summary["practice_wrong_restriction"] == 0


def test_ambiguity_never_retrieves() -> None:
    fake = FakeRetrieval(RetrievalResult("ok", [], 0, 0, 0))
    out = run(
        evaluate_question(row(question="atto della pratica Beta", practice="ambigua"), fake, None)
    )
    assert out.outcome == "practice_choice" and fake.scopes == []
    assert summarise([out])["practice_accuracy"] == 1.0


def test_wrong_restriction_is_counted() -> None:
    fake = FakeRetrieval(RetrievalResult("not_found", [], 0, 0, 3, "none"))
    out = run(evaluate_question(row(practice=""), fake, None))
    assert out.practice_path == "Alfa Uno"
    summary = summarise([out])
    assert summary["practice_wrong_restriction"] == 1 and summary["practice_accuracy"] == 0.0
    assert summary["false_not_found_rate"] == 1.0


def test_not_found_metrics_split_answerable_and_unanswerable() -> None:
    nf = RetrievalResult("not_found", [], 0, 0, 1)
    ok = RetrievalResult("ok", [passage("S1", "Beta Due/Atti/citazione.pdf")], 1, 1, 1, "dense")
    outcomes = [
        run(
            evaluate_question(row(id="u1", answerable=False, documents=()), FakeRetrieval(nf), None)
        ),
        run(
            evaluate_question(row(id="u2", answerable=False, documents=()), FakeRetrieval(ok), None)
        ),
        run(evaluate_question(row(id="a1", question="domanda libera"), FakeRetrieval(ok), None)),
    ]
    summary = summarise(outcomes)
    assert summary["not_found_accuracy"] == 0.5 and summary["false_not_found_rate"] == 0.0
    assert summary["doc_recall_at_5"] == 0.0
    assert summary["relevance_paths"] == {"dense": 2, "none": 1}


def test_citations_are_verified_with_the_same_filter() -> None:
    result = RetrievalResult("ok", [passage("S1", "Alfa Uno/Contratti/locazione.pdf")], 1, 1, 4)

    async def generate(question: str, passages: list[RetrievedPassage]) -> str:
        return "Il canone e mille [S1] e [S9] e [3]."

    out = run(evaluate_question(row(question="domanda libera"), FakeRetrieval(result), generate))
    assert out.generated and out.cited_valid == 1 and out.cited_labels == ("S1",)
    summary = summarise([out])
    assert summary["citation_validity"] == 1.0 and summary["answer_has_citation"] == 1.0
    assert summary["citation_accuracy"] == 1.0


# --- reports -----------------------------------------------------------------------------------


def test_stdout_report_has_only_counts_and_metrics(tmp_path: Path) -> None:
    markers = {c: f"MARKER-PII-{uuid4()}" for c in ("id", "question", "practice", "doc")}
    gold = GoldRow(
        2, markers["id"], "taratura", markers["question"] + " Alfa Uno", markers["practice"],
        (markers["doc"],), True,
    )  # fmt: skip
    result = RetrievalResult("ok", [passage("S1", markers["doc"])], 1, 1, 2, "coverage")
    outcomes = run(run_questions([gold], FakeRetrieval(result), None))
    by_part = {"taratura": summarise(outcomes)}
    printed = "\n".join(format_report(by_part))
    for marker in markers.values():
        if marker in printed:
            pytest.fail("il report a video contiene un dato del gold privato")
    assert printed.startswith("taratura: questions=1 ")
    assert "doc_recall_at_5=1.0" in printed
    detail = write_details(tmp_path, outcomes, by_part)
    body = json.loads(detail.read_text(encoding="utf-8"))
    assert body["questions"][0]["id"] == markers["id"]
    assert markers["question"] not in detail.read_text(encoding="utf-8")


def test_outcome_repr_hides_names() -> None:
    o = QuestionOutcome(row(id="MARKER-X"), "ok", "none", "Alfa Uno", ("Alfa Uno/x.pdf",))
    if "Alfa" in repr(o) or "MARKER-X" in repr(o):
        pytest.fail("repr con dati")


def test_the_synthetic_examples_in_the_repository_are_valid() -> None:
    folder = Path(__file__).resolve().parents[3] / "eval" / "private" / "examples"
    if not folder.is_dir():
        pytest.skip("repository examples not mounted")
    assert len(load_gold(folder / "domande.csv")) == 4

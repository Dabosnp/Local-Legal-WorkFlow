"""Client and case filters in the message (plan 009, step 8; F-47, D6, ADR 005)."""

import logging

import pytest

from llw_core.rag.query_filters import (
    EMPTY_QUESTION_MESSAGE,
    WARNING_BAD_VALUE,
    WARNING_UNKNOWN_FILTER,
    parse_question,
)

MARKER = "MARKER-PII-77aa"


def test_client_and_case_filters_are_extracted() -> None:
    parsed = parse_question("[cliente=Rossi] [fascicolo=2026-014] qual e' l'importo?")
    assert parsed.filters == {"cliente": "Rossi", "fascicolo": "2026-014"}
    assert parsed.question == "qual e' l'importo?" and parsed.warnings == []


@pytest.mark.parametrize(
    "text",
    [
        "testo [cliente=Rossi]",
        "prima [cliente=Rossi] dopo",
        "[cliente = Rossi] testo",
        "[ cliente=Rossi ] testo",
        "[CLIENTE=Rossi] testo",
        "[Cliente=Rossi]testo",
    ],
)
def test_filters_in_any_position_with_spaces_and_case(text: str) -> None:
    parsed = parse_question(text)
    assert parsed.filters == {"cliente": "Rossi"}
    assert "[" not in parsed.question and parsed.question.startswith(("testo", "prima", "dopo"))


def test_the_question_is_cleaned_of_extra_spaces() -> None:
    assert parse_question("a  [cliente=X]   b").question == "a b"


def test_values_may_contain_spaces_and_symbols() -> None:
    parsed = parse_question("[cliente=Rossi Mario S.r.l.] [fascicolo=2026/14] domanda")
    assert parsed.filters == {"cliente": "Rossi Mario S.r.l.", "fascicolo": "2026/14"}


def test_unknown_keys_stay_in_the_text_with_a_fixed_warning() -> None:
    parsed = parse_question(f"[data=2026-01-01] quando? [cliente=Rossi] {MARKER}")
    assert parsed.filters == {"cliente": "Rossi"}
    assert "[data=2026-01-01]" in parsed.question
    assert parsed.warnings == [WARNING_UNKNOWN_FILTER]
    assert "2026" not in WARNING_UNKNOWN_FILTER  # the warning never echoes the input


@pytest.mark.parametrize("bad", ["", " ", "x" * 201, "a\x00b", "a\nb", "a\tb"])
def test_bad_values_are_ignored_with_a_warning(bad: str) -> None:
    parsed = parse_question(f"[cliente={bad}] domanda")
    assert parsed.filters == {}
    assert parsed.warnings == [WARNING_BAD_VALUE]
    assert parsed.question == "domanda"


def test_value_of_exactly_200_characters_is_accepted() -> None:
    assert parse_question(f"[cliente={'x' * 200}] q").filters == {"cliente": "x" * 200}


def test_hostile_values_are_kept_verbatim_for_the_predicate_to_neutralise() -> None:
    parsed = parse_question("[cliente=' OR 1=1 --] q")
    assert parsed.filters == {"cliente": "' OR 1=1 --"}
    parsed = parse_question("[cliente=100%_x] q")
    assert parsed.filters == {"cliente": "100%_x"}


def test_citation_like_brackets_are_not_filters() -> None:
    parsed = parse_question("che cosa dice [1] e [S2] sull'art. 1453?")
    assert parsed.filters == {} and parsed.warnings == []
    assert parsed.question == "che cosa dice [1] e [S2] sull'art. 1453?"


def test_empty_question_after_the_filters() -> None:
    parsed = parse_question("[cliente=Rossi]")
    assert parsed.question == "" and parsed.filters == {"cliente": "Rossi"}
    assert EMPTY_QUESTION_MESSAGE == "Scrivere una domanda oltre ai filtri."


def test_a_repeated_filter_keeps_the_last_value() -> None:
    assert parse_question("[cliente=A] [cliente=B] q").filters == {"cliente": "B"}


def test_no_filter_means_untouched_text() -> None:
    parsed = parse_question("  domanda semplice  ")
    assert parsed.filters == {} and parsed.warnings == [] and parsed.question == "domanda semplice"


def test_values_never_reach_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        parse_question(f"[cliente={MARKER}] [fascicolo={MARKER}] [data={MARKER}] {MARKER}")
    if MARKER in " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records):
        pytest.fail("value in the logs")


@pytest.mark.parametrize("bad", ["\\", "\\\\", " \\ ", "\\\x00"])
def test_a_value_that_is_empty_once_cleaned_is_refused(bad: str) -> None:
    # `[cliente=\\]` would become LIKE '%%' and filter nothing: refused with the warning.
    parsed = parse_question(f"[cliente={bad}] domanda")
    assert parsed.filters == {}
    assert parsed.warnings == [WARNING_BAD_VALUE]
    assert parsed.question == "domanda"


def test_practice_syntax_is_extracted_without_touching_other_filters() -> None:
    parsed = parse_question("[pratica=Rossi Mario] [cliente=Rossi] qual e' l'importo?")
    assert parsed.practice == "Rossi Mario"
    assert parsed.filters == {"cliente": "Rossi"}
    assert parsed.question == "qual e' l'importo?" and parsed.warnings == [] and not parsed.reset


@pytest.mark.parametrize("word", ["tutte", "TUTTE", " tutto "])
def test_practice_all_is_a_reset(word: str) -> None:
    parsed = parse_question(f"[pratica={word}] domanda")
    assert parsed.reset and parsed.practice is None and parsed.question == "domanda"


def test_reset_phrase_in_the_question_is_a_reset_and_is_removed() -> None:
    parsed = parse_question("cerca il contratto in tutto l'archivio")
    assert parsed.reset and "archivio" not in parsed.question.lower()


@pytest.mark.parametrize("bad", ["", " ", "x" * 201, "a\x00b", "a\nb", "\\"])
def test_bad_practice_value_is_ignored_with_a_fixed_warning(bad: str) -> None:
    parsed = parse_question(f"[pratica={bad}] domanda")
    assert parsed.practice is None and not parsed.reset
    assert parsed.warnings == [WARNING_BAD_VALUE] and parsed.question == "domanda"


def test_only_the_practice_syntax_leaves_an_empty_question() -> None:
    assert parse_question("[pratica=Rossi]").question == ""

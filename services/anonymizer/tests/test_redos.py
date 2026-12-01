"""Pathological inputs of 100,000 characters must not make the rules slow (R4)."""

import time

import pytest

from llw_anonymizer.rules import detect

SIZE = 100_000
LIMIT_SECONDS = 2.0  # wide limit: a ReDoS is orders of magnitude slower, CI machines vary

CASES = {
    "digits": "1" * SIZE,
    "digits_and_spaces": "1 " * (SIZE // 2),
    "digits_and_slashes": "1/" * (SIZE // 2),
    "letters": "A" * SIZE,
    "register_repeated": "R.G. " * (SIZE // 5),
    "at_and_dots": "a@." * (SIZE // 3),
    "dots_and_at": ".@" * (SIZE // 2),
    "mixed_separators": "3 -./" * (SIZE // 5),
    "date_like": "12/03/19" * (SIZE // 8),
    "iban_like": "IT60 " * (SIZE // 5),
    "plate_like": "AB 123 " * (SIZE // 7),
    "keywords": "tel. nato " * (SIZE // 10),
    # Plan 006, step 9: support rules for persons, companies and addresses.
    "titles": "Avv. " * (SIZE // 5),
    "title_and_capitals": "Avv. Mario " * (SIZE // 11),
    "via_repeated": "via " * (SIZE // 4),
    "via_capitals": "Via Roma " * (SIZE // 9),
    "legal_forms": "S.r.l. " * (SIZE // 7),
    "capitals_and_forms": "Alfa Beta & C. " * (SIZE // 15),
    "capital_words": "Alfa " * (SIZE // 5),
    # Plan 006, step 14 follow-ups: foreign forms, liquidation status, bodies by keyword.
    "foreign_forms": "Alfa Ltd. " * (SIZE // 10),
    "capitals_then_gmbh": "Alfa Beta " * (SIZE // 10) + "GmbH",
    "liquidation": "S.p.A. in liquidazione " * (SIZE // 22),
    "keyword_bodies": "Cooperativa Alfa " * (SIZE // 17),
    "keyword_only": "Tenuta " * (SIZE // 7),
    "ditta_lower": "ditta Alfa " * (SIZE // 11),
    # Review of plan 006, round 1: hyphen and dot classes that overlapped with the separators.
    "hyphen_initials": "A-" * (SIZE // 2),
    "hyphen_words": "Sentenza-Cassazione-" * (SIZE // 20),
    "dotted_initials": "A." * (SIZE // 2),
    "apostrophe_initials": "A'" * (SIZE // 2),
    "curly_apostrophe_initials": "A’" * (SIZE // 2),
    "via_dotted_initials": "Via " + "A." * ((SIZE - 4) // 2),
    "via_apostrophe_initials": "Via " + "A'" * ((SIZE - 4) // 2),
    "via_hyphen_words": "Via " + "A-" * ((SIZE - 4) // 2),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_detect_is_fast_on_pathological_input(name: str) -> None:
    text = CASES[name]
    assert len(text) >= SIZE - 10
    start = time.perf_counter()
    detect(text)
    elapsed = time.perf_counter() - start
    if elapsed > LIMIT_SECONDS:
        pytest.fail(f"troppo lento: {name}")


def test_owned_by_stays_linear_on_pathological_text() -> None:
    from llw_anonymizer.pipeline import _OWNED_BY

    for text in (
        " di " + "A" * SIZE + "!",
        " di " + "A " * (SIZE // 2) + "!",
        " di " + "A-" * SIZE,
    ):
        start = time.perf_counter()
        _OWNED_BY.search(text)
        assert time.perf_counter() - start < LIMIT_SECONDS

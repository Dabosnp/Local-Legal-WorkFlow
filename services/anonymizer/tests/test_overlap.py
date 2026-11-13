"""Overlap resolution: longest wins, then score, then type priority."""

from llw_anonymizer.entities import EntityType, Span
from llw_anonymizer.rules.overlap import resolve


def _s(type_: EntityType, start: int, end: int, score: float = 1.0) -> Span:
    return Span(type_, start, end, score)


def test_longest_wins() -> None:
    iban = _s(EntityType.IBAN, 0, 27)
    piva = _s(EntityType.PIVA, 10, 21)
    assert resolve([piva, iban]) == [iban]


def test_equal_length_higher_score_wins() -> None:
    low = _s(EntityType.CF, 0, 10, 0.6)
    high = _s(EntityType.PIVA, 0, 10, 1.0)
    assert resolve([low, high]) == [high]


def test_equal_length_and_score_uses_priority() -> None:
    cf = _s(EntityType.CF, 0, 10)
    phone = _s(EntityType.TELEFONO, 0, 10)
    piva = _s(EntityType.PIVA, 0, 10)
    assert resolve([phone, piva, cf]) == [cf]
    assert resolve([phone, piva]) == [piva]


def test_disjoint_spans_are_kept_and_sorted() -> None:
    a, b = _s(EntityType.CF, 20, 30), _s(EntityType.IBAN, 0, 10)
    assert resolve([a, b]) == [b, a]


def test_adjacent_spans_do_not_overlap() -> None:
    a, b = _s(EntityType.CF, 0, 5), _s(EntityType.IBAN, 5, 9)
    assert resolve([a, b]) == [a, b]


def test_idempotent_and_deterministic() -> None:
    spans = [
        _s(EntityType.CF, 0, 16),
        _s(EntityType.PIVA, 5, 16),
        _s(EntityType.EMAIL, 14, 30),
        _s(EntityType.TELEFONO, 28, 40),
    ]
    once = resolve(spans)
    assert resolve(once) == once
    assert resolve(list(reversed(spans))) == once
    for left, right in zip(once, once[1:], strict=False):
        assert left.end <= right.start


def test_partial_overlap_is_merged_into_the_union_with_the_winner_type() -> None:
    cf = _s(EntityType.CF, 0, 16)
    phone = _s(EntityType.TELEFONO, 10, 30, 0.9)
    assert resolve([cf, phone]) == [Span(EntityType.TELEFONO, 0, 30, 0.9)]
    assert resolve([phone, cf]) == [Span(EntityType.TELEFONO, 0, 30, 0.9)]


def test_chain_of_partial_overlaps_covers_everything() -> None:
    a = _s(EntityType.RG, 0, 9, 0.9)
    b = _s(EntityType.TARGA, 5, 12)
    c = _s(EntityType.DATA_NASCITA, 8, 20)
    merged = resolve([a, b, c])
    assert [(s.start, s.end) for s in merged] == [(0, 20)]


def test_property_every_input_character_stays_covered() -> None:
    import random

    rng = random.Random(20261110)
    types = list(EntityType)
    for _ in range(2000):
        spans = []
        for _ in range(rng.randint(1, 8)):
            start = rng.randint(0, 40)
            spans.append(
                Span(
                    rng.choice(types),
                    start,
                    start + rng.randint(1, 15),
                    rng.choice([0.6, 0.9, 1.0]),
                )
            )
        out = resolve(spans)
        covered_in = {i for s in spans for i in range(s.start, s.end)}
        covered_out = {i for s in out for i in range(s.start, s.end)}
        assert covered_in == covered_out
        for left, right in zip(out, out[1:], strict=False):
            assert left.end <= right.start
        assert resolve(out) == out
        assert resolve(list(reversed(spans))) == out


# -- plan 006, D6: model spans against rule spans ------------------------------------------------
def _m(type_: EntityType, start: int, end: int, score: float = 0.9) -> Span:
    return Span(type_, start, end, score, "model")


def test_rule_span_stays_whole_inside_a_model_span() -> None:
    text = "Sig. Mario RSSMRA85T10A562S Rossi"
    cf = _s(EntityType.CF, 11, 27)
    person = _m(EntityType.PERSONA, 5, 33)
    out = resolve([person, cf], text)
    assert out == [_m(EntityType.PERSONA, 5, 11), cf, _m(EntityType.PERSONA, 27, 33)]


def test_model_parts_without_letters_or_digits_are_dropped() -> None:
    text = "ab, RSSMRA85T10A562S, cd"
    cf = _s(EntityType.CF, 4, 20)
    out = resolve([_m(EntityType.PERSONA, 2, 22), cf], text)
    assert out == [cf]


def test_model_against_model_is_a_union() -> None:
    out = resolve([_m(EntityType.PERSONA, 0, 10, 0.9), _m(EntityType.SOCIETA, 5, 20, 0.8)])
    assert out == [_m(EntityType.SOCIETA, 0, 20, 0.8)]


def test_property_model_and_rule_spans() -> None:
    import random

    rng = random.Random(20261113)
    alphabet = "ab1 ,.-"
    types = list(EntityType)
    for _ in range(2000):
        text = "".join(rng.choice(alphabet) for _ in range(60))
        spans = []
        for _ in range(rng.randint(1, 8)):
            start = rng.randint(0, 50)
            spans.append(
                Span(
                    rng.choice(types),
                    start,
                    min(60, start + rng.randint(1, 15)),
                    rng.choice([0.6, 0.9, 1.0]),
                    rng.choice(["rule", "model"]),
                )
            )
        out = resolve(spans, text)
        alnum_in = {i for s in spans for i in range(s.start, s.end) if text[i].isalnum()}
        alnum_out = {i for s in out for i in range(s.start, s.end) if text[i].isalnum()}
        assert alnum_in <= alnum_out
        for left, right in zip(out, out[1:], strict=False):
            assert left.end <= right.start
        assert resolve(out, text) == out
        assert resolve(list(reversed(spans)), text) == out
        rule_in = [s for s in spans if s.source == "rule"]
        rule_cover = {i for s in rule_in for i in range(s.start, s.end)}
        rule_out = {i for s in out if s.source == "rule" for i in range(s.start, s.end)}
        assert rule_cover == rule_out

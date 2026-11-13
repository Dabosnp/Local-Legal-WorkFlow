"""Resolution of overlapping spans."""

from collections.abc import Iterable

from llw_anonymizer.entities import EntityType, Span

PRIORITY: tuple[EntityType, ...] = (
    EntityType.IBAN,
    EntityType.CF,
    EntityType.PIVA,
    EntityType.EMAIL,
    EntityType.TELEFONO,
    EntityType.RG,
    EntityType.TARGA,
    EntityType.DATA_NASCITA,
    EntityType.PERSONA,
    EntityType.SOCIETA,
    EntityType.INDIRIZZO,
)


def _priority(type_: EntityType) -> int:
    return PRIORITY.index(type_) if type_ in PRIORITY else len(PRIORITY)


def _rank(span: Span) -> tuple[int, float, int, str]:
    """Lower is better: longest, then highest score, then type priority."""
    return (-(span.end - span.start), -span.score, _priority(span.type), span.type.value)


def resolve(spans: Iterable[Span]) -> list[Span]:
    """Return non-overlapping spans sorted by position (deterministic and idempotent).

    Overlapping spans are merged into their union, typed as the winner (longest, then highest
    score, then type priority). The union keeps every character that any input span covered:
    dropping the loser would leave part of a sensitive value in clear (fail-open).
    """
    ordered = sorted(spans, key=lambda s: (s.start, s.end, _rank(s)))
    result: list[Span] = []
    for span in ordered:
        if result and span.start < result[-1].end:
            last = result[-1]
            winner = span if _rank(span) < _rank(last) else last
            result[-1] = Span(winner.type, last.start, max(last.end, span.end), winner.score)
        else:
            result.append(span)
    return result

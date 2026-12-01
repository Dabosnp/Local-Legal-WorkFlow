"""Resolution of overlapping spans (plan 005; model spans from plan 006, D6 proposal A)."""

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


def _union(spans: Iterable[Span]) -> list[Span]:
    """Overlapping spans merged into their union, typed as the winner (plan 005 behaviour)."""
    ordered = sorted(spans, key=lambda s: (s.start, s.end, _rank(s)))
    result: list[Span] = []
    for span in ordered:
        if result and span.start < result[-1].end:
            last = result[-1]
            winner = span if _rank(span) < _rank(last) else last
            result[-1] = Span(
                winner.type, last.start, max(last.end, span.end), winner.score, winner.source
            )
        else:
            result.append(span)
    return result


def _outside(span: Span, rules: list[Span], text: str | None) -> list[Span]:
    """Parts of a model span not covered by rule spans; parts without letters or digits drop."""
    pieces: list[Span] = []
    cursor = span.start
    for rule in rules:
        if rule.end <= cursor or rule.start >= span.end:
            continue
        if rule.start > cursor:
            pieces.append(Span(span.type, cursor, rule.start, span.score, span.source))
        cursor = max(cursor, rule.end)
    if cursor < span.end:
        pieces.append(Span(span.type, cursor, span.end, span.score, span.source))
    if text is None:
        return pieces
    return [p for p in pieces if any(c.isalnum() for c in text[p.start : p.end])]


def resolve(spans: Iterable[Span], text: str | None = None) -> list[Span]:
    """Return non-overlapping spans sorted by position (deterministic and idempotent).

    - rule against rule: union typed as the winner (longest, then score, then priority); the
      union keeps every character any rule covered (dropping the loser would be fail-open);
    - model against model: union, as above;
    - model against rule: the rule span stays whole with its type (a CF inside a long model
      span stays a CF); the model span keeps only its parts outside the rules, and with
      ``text`` the parts without letters or digits are dropped.
    """
    items = list(spans)
    rules = _union(s for s in items if s.source == "rule")
    model = _union(s for s in items if s.source == "model")
    kept = [piece for span in model for piece in _outside(span, rules, text)]
    return sorted(rules + kept, key=lambda s: (s.start, s.end))

"""Sliding windows over the tokens of a long text (pure, testable without torch).

The text is tokenized once; offsets are character indexes of the Python ``str`` (code points),
consistent with ``Span``. Each window holds at most ``size`` content tokens (the special tokens
are added by the backend) and overlaps the previous one by ``stride`` tokens. In an overlap the
prediction of the window where the token is farther from the edge wins.
"""

from __future__ import annotations

from collections.abc import Sequence


def plan_windows(n_tokens: int, size: int, stride: int) -> list[tuple[int, int]]:
    """``(start, end)`` token ranges covering ``0..n_tokens`` (end excluded)."""
    if size <= 0 or not 0 <= stride < size:
        raise ValueError("finestra non valida")
    if n_tokens <= 0:
        return []
    windows: list[tuple[int, int]] = []
    start = 0
    step = size - stride
    while True:
        end = min(start + size, n_tokens)
        windows.append((start, end))
        if end >= n_tokens:
            return windows
        start += step


def merge[T](
    n_tokens: int,
    windows: Sequence[tuple[int, int]],
    per_window: Sequence[Sequence[T]],
) -> list[T]:
    """One prediction per token: the one from the window where the token is most central."""
    if len(windows) != len(per_window):
        raise ValueError("finestre e predizioni non coerenti")
    best: list[T | None] = [None] * n_tokens
    distance = [-1] * n_tokens
    for (start, end), predictions in zip(windows, per_window, strict=True):
        if len(predictions) != end - start:
            raise ValueError("predizioni non coerenti con la finestra")
        last = n_tokens - 1
        for offset, prediction in enumerate(predictions):
            index = start + offset
            # The text edges are not window edges: a token there is as central as it can be.
            left = index - start if start > 0 else index + n_tokens
            right = end - 1 - index if end < n_tokens else last - index + n_tokens
            score = min(left, right)
            if score > distance[index]:
                distance[index] = score
                best[index] = prediction
    if any(item is None for item in best):
        raise ValueError("token senza predizione")
    return [item for item in best if item is not None]

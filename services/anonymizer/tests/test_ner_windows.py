"""Sliding windows of the NER backend (pure, no torch)."""

import random

import pytest

from llw_anonymizer.ner.windows import merge, plan_windows


def test_short_text_is_one_window() -> None:
    assert plan_windows(10, 100, 20) == [(0, 10)]
    assert plan_windows(0, 100, 20) == []


def test_windows_cover_every_token_with_the_given_overlap() -> None:
    windows = plan_windows(250, 100, 20)
    assert windows == [(0, 100), (80, 180), (160, 250)]
    covered: set[int] = set()
    for start, end in windows:
        covered.update(range(start, end))
    assert covered == set(range(250))


@pytest.mark.parametrize("n,size,stride", [(1, 4, 0), (1000, 64, 8), (4676, 1022, 128), (7, 3, 1)])
def test_windows_property(n: int, size: int, stride: int) -> None:
    windows = plan_windows(n, size, stride)
    assert windows[0][0] == 0 and windows[-1][1] == n
    for (s1, e1), (s2, _) in zip(windows, windows[1:], strict=False):
        assert e1 - s1 == size
        assert e1 - s2 == stride


def test_invalid_window_sizes() -> None:
    with pytest.raises(ValueError):
        plan_windows(10, 0, 0)
    with pytest.raises(ValueError):
        plan_windows(10, 10, 10)


def test_merge_prefers_the_most_central_window() -> None:
    windows = plan_windows(14, 8, 4)  # (0, 8), (4, 12), (8, 14)
    per_window = [[f"w{i}"] * (e - s) for i, (s, e) in enumerate(windows)]
    merged = merge(14, windows, per_window)
    assert merged[:4] == ["w0"] * 4
    # Token 5: distance 2 from the right edge of w0, 1 from the left edge of w1 -> w0.
    assert merged[5] == "w0"
    # Token 6: distance 1 in w0, 2 in w1 -> w1.
    assert merged[6] == "w1"
    assert merged[-1] == "w2"
    assert len(merged) == 14


def test_entity_across_two_windows_is_rebuilt() -> None:
    n = 30
    windows = plan_windows(n, 12, 4)
    truth = ["O"] * n
    for i in range(9, 13):
        truth[i] = "PER"
    per_window = [truth[s:e] for s, e in windows]
    assert merge(n, windows, per_window) == truth


def test_merge_is_deterministic_on_random_inputs() -> None:
    rng = random.Random(7)
    for _ in range(50):
        n = rng.randint(1, 300)
        size = rng.randint(2, 40)
        stride = rng.randint(0, size - 1)
        windows = plan_windows(n, size, stride)
        per_window = [[(i, s) for i in range(s, e)] for s, e in windows]
        merged = merge(n, windows, per_window)
        assert [m[0] for m in merged] == list(range(n))


def test_merge_rejects_inconsistent_inputs() -> None:
    with pytest.raises(ValueError):
        merge(4, [(0, 4)], [["a", "b"]])
    with pytest.raises(ValueError):
        merge(4, [(0, 4)], [])

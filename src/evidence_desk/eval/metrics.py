"""Retrieval and abstention metrics over passage-level gold judgments."""

from __future__ import annotations

import math
from collections.abc import Sequence


def gold_ranks(relevance: Sequence[set[int]]) -> dict[int, int]:
    """First rank at which each gold group appears.

    ``relevance[i]`` is the set of gold groups satisfied by the passage at rank i+1.
    """
    first: dict[int, int] = {}
    for rank, groups in enumerate(relevance, 1):
        for group in groups:
            first.setdefault(group, rank)
    return first


def recall_at_k(relevance: Sequence[set[int]], total: int, k: int) -> float:
    return sum(rank <= k for rank in gold_ranks(relevance).values()) / total


def reciprocal_rank(relevance: Sequence[set[int]], k: int = 10) -> float:
    return next((1 / rank for rank, groups in enumerate(relevance[:k], 1) if groups), 0.0)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else float("nan")


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)] if ordered else float("nan")


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval, to show how wide small-sample rates really are."""
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return (max(0.0, centre - half), min(1.0, centre + half))

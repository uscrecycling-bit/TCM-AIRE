"""统计检验：疗效验证所需的效应量、置信区间、置换检验、多重比较校正、校准。"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from statistics import fmean, stdev


def cohens_d(a: Sequence[float], b: Sequence[float]) -> float:
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        raise ValueError("need >=2 samples per group")
    pooled = math.sqrt(((na - 1) * stdev(a) ** 2 + (nb - 1) * stdev(b) ** 2) / (na + nb - 2))
    return 0.0 if pooled == 0 else (fmean(a) - fmean(b)) / pooled


def wilson_ci(successes: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """比例的 Wilson 置信区间（默认 95%）。"""
    if n <= 0:
        raise ValueError("n must be positive")
    p = successes / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def permutation_test(
    a: Sequence[float], b: Sequence[float], n_perm: int = 10_000, seed: int = 0
) -> float:
    """双侧均值差置换检验 p 值（固定随机种子，保证可复现）。"""
    rng = random.Random(seed)
    observed = abs(fmean(a) - fmean(b))
    pooled = list(a) + list(b)
    na = len(a)
    hits = 0
    for _ in range(n_perm):
        rng.shuffle(pooled)
        if abs(fmean(pooled[:na]) - fmean(pooled[na:])) >= observed - 1e-12:
            hits += 1
    return (hits + 1) / (n_perm + 1)


def benjamini_hochberg(pvalues: Sequence[float]) -> list[float]:
    """BH 校正后的 q 值，顺序与输入一致。"""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    q = [0.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, pvalues[i] * m / rank)
        q[i] = prev
    return q


def brier_score(probs: Sequence[float], outcomes: Sequence[int]) -> float:
    if len(probs) != len(outcomes) or not probs:
        raise ValueError("length mismatch or empty")
    return fmean((p - y) ** 2 for p, y in zip(probs, outcomes, strict=True))


def expected_calibration_error(probs: Sequence[float], outcomes: Sequence[int], bins: int = 10) -> float:
    n = len(probs)
    ece = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, p in enumerate(probs) if lo <= p < hi or (b == bins - 1 and p == 1.0)]
        if idx:
            conf = fmean(probs[i] for i in idx)
            acc = fmean(outcomes[i] for i in idx)
            ece += len(idx) / n * abs(conf - acc)
    return ece

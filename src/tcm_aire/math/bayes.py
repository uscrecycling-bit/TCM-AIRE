"""贝叶斯方法：证候后验概率。使用对数空间避免下溢。"""

from __future__ import annotations

import math
from collections.abc import Mapping


def normalize(scores: Mapping[str, float]) -> dict[str, float]:
    total = sum(scores.values())
    if total <= 0:
        raise ValueError("scores must sum to a positive value")
    return {k: v / total for k, v in scores.items()}


def softmax_log(log_scores: Mapping[str, float]) -> dict[str, float]:
    m = max(log_scores.values())
    exp = {k: math.exp(v - m) for k, v in log_scores.items()}
    return normalize(exp)


def naive_bayes_posterior(
    priors: Mapping[str, float],
    likelihoods: Mapping[str, Mapping[str, float]],
    present: set[str],
    absent: set[str] | None = None,
    eps: float = 1e-6,
) -> dict[str, float]:
    """朴素贝叶斯证候后验。

    priors:      证候 -> P(证候)
    likelihoods: 证候 -> {症状 -> P(症状出现 | 证候)}
    present:     出现的症状集合
    absent:      明确否认的症状集合
    """
    absent = absent or set()
    logs: dict[str, float] = {}
    for syn, prior in priors.items():
        if prior <= 0:
            continue
        lp = math.log(prior)
        table = likelihoods.get(syn, {})
        for s in present:
            lp += math.log(min(max(table.get(s, eps), eps), 1 - eps))
        for s in absent:
            lp += math.log(1 - min(max(table.get(s, eps), eps), 1 - eps))
        logs[syn] = lp
    return softmax_log(logs)


def entropy(dist: Mapping[str, float]) -> float:
    """分布熵（比特），作为辨证不确定度指标。"""
    return -sum(p * math.log2(p) for p in dist.values() if p > 0)

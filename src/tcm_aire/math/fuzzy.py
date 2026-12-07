"""模糊集方法：症状隶属度与证候模糊评分。纯函数，无 I/O。"""

from __future__ import annotations

from collections.abc import Mapping


def triangular(x: float, a: float, b: float, c: float) -> float:
    """三角隶属函数，a <= b <= c。"""
    if not a <= b <= c:
        raise ValueError("require a <= b <= c")
    if x <= a or x >= c:
        return 1.0 if x == b else 0.0
    return (x - a) / (b - a) if x <= b else (c - x) / (c - b)


def severity_membership(level: int, max_level: int = 3) -> float:
    """将症状分级（0=无 … max_level=重）映射到 [0,1] 隶属度。"""
    if not 0 <= level <= max_level:
        raise ValueError("level out of range")
    return level / max_level


def syndrome_score(
    observed: Mapping[str, float],
    weights: Mapping[str, float],
    primary: frozenset[str] = frozenset(),
) -> float:
    """加权模糊评分 ∈ [0,1]。

    observed: 症状ID -> 隶属度 [0,1]
    weights:  证候的症状ID -> 权重 [0,1]
    primary:  主症集合；若主症全缺，得分上限为 0.5
    """
    total = sum(weights.values())
    if total <= 0:
        return 0.0
    score = sum(w * observed.get(s, 0.0) for s, w in weights.items()) / total
    if primary and not any(observed.get(s, 0.0) > 0 for s in primary):
        score = min(score, 0.5)
    return score


def fuzzy_and(*values: float) -> float:
    return min(values)


def fuzzy_or(*values: float) -> float:
    return max(values)

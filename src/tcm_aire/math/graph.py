"""图论方法：共现网络、药对挖掘、中心度。仅依赖标准库。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from itertools import combinations


def cooccurrence(transactions: Iterable[Iterable[str]]) -> Counter[tuple[str, str]]:
    """统计两两共现次数（如方剂中的药对）。键为排序后的二元组。"""
    counts: Counter[tuple[str, str]] = Counter()
    for items in transactions:
        for a, b in combinations(sorted(set(items)), 2):
            counts[(a, b)] += 1
    return counts


def association_rules(
    transactions: list[set[str]], min_support: float = 0.1, min_confidence: float = 0.5
) -> list[dict]:
    """单前件关联规则 a -> b，返回 support / confidence / lift。"""
    n = len(transactions)
    if n == 0:
        return []
    item_count: Counter[str] = Counter(i for t in transactions for i in t)
    pairs = cooccurrence(transactions)
    rules = []
    for (a, b), c in pairs.items():
        support = c / n
        if support < min_support:
            continue
        for x, y in ((a, b), (b, a)):
            conf = c / item_count[x]
            if conf >= min_confidence:
                lift = conf / (item_count[y] / n)
                rules.append({"antecedent": x, "consequent": y, "support": support, "confidence": conf, "lift": lift})
    return sorted(rules, key=lambda r: (-r["lift"], -r["support"]))


def degree_centrality(edges: Iterable[tuple[str, str]]) -> dict[str, float]:
    neighbors: dict[str, set[str]] = {}
    for a, b in edges:
        neighbors.setdefault(a, set()).add(b)
        neighbors.setdefault(b, set()).add(a)
    n = len(neighbors)
    if n <= 1:
        return {k: 0.0 for k in neighbors}
    return {k: len(v) / (n - 1) for k, v in neighbors.items()}

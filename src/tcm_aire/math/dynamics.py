"""动力系统方法：病机演变的离散马尔可夫链。"""

from __future__ import annotations

Matrix = dict[str, dict[str, float]]


def validate_transition(P: Matrix, tol: float = 1e-9) -> None:
    for s, row in P.items():
        if any(p < 0 for p in row.values()):
            raise ValueError(f"negative probability in row {s}")
        if abs(sum(row.values()) - 1.0) > tol:
            raise ValueError(f"row {s} does not sum to 1")


def step(dist: dict[str, float], P: Matrix) -> dict[str, float]:
    out: dict[str, float] = {}
    for s, p in dist.items():
        for t, q in P.get(s, {s: 1.0}).items():
            out[t] = out.get(t, 0.0) + p * q
    return out


def evolve(dist: dict[str, float], P: Matrix, steps: int) -> list[dict[str, float]]:
    """返回从第 0 步到第 steps 步的状态分布轨迹。"""
    validate_transition(P)
    traj = [dict(dist)]
    for _ in range(steps):
        traj.append(step(traj[-1], P))
    return traj


def stationary(P: Matrix, iters: int = 10_000, tol: float = 1e-12) -> dict[str, float]:
    """幂迭代求平稳分布（适用于不可约非周期链）。"""
    validate_transition(P)
    states = sorted(set(P) | {t for r in P.values() for t in r})
    dist = {s: 1 / len(states) for s in states}
    for _ in range(iters):
        nxt = step(dist, P)
        if max(abs(nxt.get(s, 0) - dist.get(s, 0)) for s in states) < tol:
            return nxt
        dist = nxt
    return dist


def most_likely_path(start: str, P: Matrix, steps: int) -> list[tuple[str, float]]:
    """贪心最可能传变路径（每步取最大转移概率）。"""
    validate_transition(P)
    path, cur, prob = [(start, 1.0)], start, 1.0
    for _ in range(steps):
        row = P.get(cur, {cur: 1.0})
        cur, q = max(row.items(), key=lambda kv: kv[1])
        prob *= q
        path.append((cur, prob))
    return path

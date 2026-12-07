"""M4 病机演变模型 —— V1.0：基于经典先验转移矩阵的马尔可夫演变。"""

from __future__ import annotations

from ..common.contracts import Evidence, ModuleRequest, ModuleResult
from ..math import bayes, dynamics

VERSION = "0.1.0"


def run(request: ModuleRequest, transitions: dynamics.Matrix, sources: dict[str, str] | None = None) -> ModuleResult:
    """inputs: {"state": {病机: 概率}, "steps": int}"""
    start = request.inputs["state"]
    steps = int(request.inputs.get("steps", 3))
    traj = dynamics.evolve(start, transitions, steps)
    top_start = max(start.items(), key=lambda kv: kv[1])[0]
    path = dynamics.most_likely_path(top_start, transitions, steps)
    sources = sources or {}
    evidence = [Evidence("source", sources.get(s, ""), p, f"path:{s}") for s, p in path]
    return ModuleResult(
        module="pathogenesis",
        version=VERSION,
        outputs={"trajectory": traj, "most_likely_path": path},
        evidence=evidence,
        uncertainty=bayes.entropy(traj[-1]),
    )

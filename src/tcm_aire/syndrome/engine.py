"""M3 辨证推理模型 —— V1.0 基线：模糊评分 × 贝叶斯先验融合，可解释。"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..common.contracts import Evidence, ModuleRequest, ModuleResult
from ..math import bayes, fuzzy

VERSION = "0.1.0"
MODEL_ID = "syndrome.baseline"


@dataclass
class SyndromeKnowledge:
    """证候知识（由 M1 知识库加载）。"""

    weights: dict[str, dict[str, float]]                    # 证候 -> {症状: 权重}
    primary: dict[str, frozenset[str]] = field(default_factory=dict)
    priors: dict[str, float] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)   # 证候 -> source_id


def run(request: ModuleRequest, kb: SyndromeKnowledge) -> ModuleResult:
    """inputs: {"symptoms": {症状ID: 分级0-3}}；输出证候概率分布与证据贡献。

    返回结果尚未经 M6 安全过滤（safety=unchecked），调用方必须经 SafetyEngine.gate。
    """
    levels: dict[str, int] = request.inputs.get("symptoms", {})
    observed = {s: fuzzy.severity_membership(v) for s, v in levels.items()}

    scores = {
        syn: fuzzy.syndrome_score(observed, w, kb.primary.get(syn, frozenset()))
        for syn, w in kb.weights.items()
    }
    prior = kb.priors or {s: 1.0 for s in scores}
    fused = {s: scores[s] * prior.get(s, 0.0) for s in scores}
    if sum(fused.values()) <= 0:
        dist = {s: 1 / len(scores) for s in scores}
    else:
        dist = bayes.normalize(fused)

    evidence: list[Evidence] = []
    for syn, w in kb.weights.items():
        for sym, wt in w.items():
            if observed.get(sym):
                evidence.append(Evidence("rule", f"{syn}<-{sym}", round(wt * observed[sym], 4), kb.sources.get(syn, "")))

    ranked = sorted(dist.items(), key=lambda kv: -kv[1])
    return ModuleResult(
        module="syndrome",
        version=VERSION,
        outputs={"distribution": dict(ranked), "top": ranked[0][0] if ranked else None},
        evidence=evidence,
        uncertainty=bayes.entropy(dist),
    )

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
    methods: dict[str, str] = field(default_factory=dict)   # 症状 -> 诊法（望/闻/问/切）

FOUR_EXAMS = ("望", "闻", "问", "切")


def run(request: ModuleRequest, kb: SyndromeKnowledge) -> ModuleResult:
    """inputs: {"symptoms": {症状ID: 分级0-3}, "modalities": ["望","闻","问"]}

    modalities：本次实际采集到的诊法。远程场景通常没有“切”（脉诊）。
    未采集诊法对应的症状按“未知”处理——从评分中剔除，而不是当作“阴性”，
    同时在输出中标明缺失的诊法，并提高不确定度。
    返回结果尚未经 M6 安全过滤（safety=unchecked），调用方必须经 SafetyEngine.gate。
    """
    levels: dict[str, int] = request.inputs.get("symptoms", {})
    modalities = tuple(request.inputs.get("modalities", FOUR_EXAMS))
    missing = [m for m in FOUR_EXAMS if m not in modalities]
    unobservable = {s for s, m in kb.methods.items() if m in missing}
    observed = {s: fuzzy.severity_membership(v) for s, v in levels.items() if s not in unobservable}

    scores = {}
    for syn, w in kb.weights.items():
        usable = {s: x for s, x in w.items() if s not in unobservable}
        primary = kb.primary.get(syn, frozenset()) - unobservable
        scores[syn] = fuzzy.syndrome_score(observed, usable, primary) if usable else 0.0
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
    outputs = {"distribution": dict(ranked), "top": ranked[0][0] if ranked else None,
               "missing_modalities": missing}
    if missing:
        outputs["note"] = f"缺少{'、'.join(missing)}诊信息，结果不确定度较高，仅供研究参考。"
    # 不确定度 = 分布熵 + 每缺一种诊法加 0.25 比特的保守惩罚（V1.x 经验值，待 M7 校准）
    return ModuleResult(
        module="syndrome",
        version=VERSION,
        outputs=outputs,
        evidence=evidence,
        uncertainty=bayes.entropy(dist) + 0.25 * len(missing),
    )

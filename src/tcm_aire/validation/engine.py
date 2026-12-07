"""M7 临床疗效验证引擎 —— 预注册分析计划 + 统计评估 + 基线对照。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from ..math import stats

VERSION = "0.1.0"


@dataclass(frozen=True)
class AnalysisPlan:
    """预注册分析计划：必须在训练/评估前固定，plan_hash 写入 model_evaluation。"""

    primary_metric: str            # 'accuracy' | 'brier' | 'ece'
    threshold: float               # 主指标达标阈值
    higher_is_better: bool
    min_n: int = 100

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.__dict__, sort_keys=True).encode()).hexdigest()


def evaluate(plan: AnalysisPlan, probs: list[float], outcomes: list[int],
             baseline_probs: list[float]) -> dict:
    n = len(outcomes)
    if n < plan.min_n:
        return {"passed": False, "reason": f"n={n} < min_n={plan.min_n}", "plan_hash": plan.hash()}

    def metric(p: list[float]) -> float:
        if plan.primary_metric == "accuracy":
            return sum((pi >= 0.5) == bool(y) for pi, y in zip(p, outcomes, strict=True)) / n
        if plan.primary_metric == "brier":
            return stats.brier_score(p, outcomes)
        if plan.primary_metric == "ece":
            return stats.expected_calibration_error(p, outcomes)
        raise ValueError(plan.primary_metric)

    m, b = metric(probs), metric(baseline_probs)
    meets = m >= plan.threshold if plan.higher_is_better else m <= plan.threshold
    beats = m >= b if plan.higher_is_better else m <= b
    correct = sum((pi >= 0.5) == bool(y) for pi, y in zip(probs, outcomes, strict=True))
    return {
        "plan_hash": plan.hash(),
        "metric": plan.primary_metric,
        "value": m,
        "baseline": b,
        "accuracy_ci95": stats.wilson_ci(correct, n),
        "brier": stats.brier_score(probs, outcomes),
        "ece": stats.expected_calibration_error(probs, outcomes),
        "meets_threshold": meets,
        "beats_baseline": beats,
        "passed": meets and beats,
    }

"""M8 自主学习与进化引擎。

闭环：采集 → 清洗/去标识 → 研究 → 训练 → 测试 → 评估 → 提出升级方案。
M8 只能“提出”升级（生成提案 + 自动开 PR），永远不能“批准”升级或改动模型状态。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path


@dataclass
class UpgradeProposal:
    target: str
    rationale: str
    candidate_metrics: dict
    baseline_metrics: dict
    recommended: bool
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    status: str = "proposed"  # 只能是 proposed；accepted/rejected 由人类在 PR 中决定
    blockers: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationEvidence:
    """Inputs required before a research upgrade can be recommended."""

    plan_sha256: str
    training_sha256: str
    test_sha256: str
    baseline_version: str
    independent_test: bool
    safety_passed: bool
    data_authorized: bool
    synthetic_only: bool


def _metric(value: object) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def propose(target: str, candidate: dict, baseline: dict, higher_is_better: dict[str, bool],
            *, evidence: EvaluationEvidence | None = None) -> UpgradeProposal:
    """Require a complete, independent and safety-checked comparison."""
    plan_ok = (isinstance(higher_is_better, dict) and bool(higher_is_better)
               and all(isinstance(k, str) and k and type(v) is bool for k, v in higher_is_better.items()))
    metrics_ok = all(isinstance(m, dict) and all(_metric(v) for v in m.values()) for m in (candidate, baseline))
    blockers = []
    if not plan_ok:
        blockers.append("invalid_metric_plan")
    if not metrics_ok or (plan_ok and not all(k in candidate and k in baseline for k in higher_is_better)):
        blockers.append("missing_or_invalid_metrics")
    if not blockers and any(
        candidate[k] < baseline[k] if higher else candidate[k] > baseline[k]
        for k, higher in higher_is_better.items()
    ):
        blockers.append("candidate_regression")
    if evidence is None:
        blockers.append("missing_evaluation_evidence")
    else:
        digests = (evidence.plan_sha256, evidence.training_sha256, evidence.test_sha256)
        if not all(isinstance(x, str) and re.fullmatch(r"[a-f0-9]{64}", x) for x in digests):
            blockers.append("invalid_evaluation_hashes")
        if evidence.training_sha256 == evidence.test_sha256 or evidence.independent_test is not True:
            blockers.append("independent_test_required")
        if not isinstance(evidence.baseline_version, str) or not evidence.baseline_version.strip():
            blockers.append("baseline_version_required")
        if evidence.safety_passed is not True:
            blockers.append("safety_gate_not_passed")
        if evidence.data_authorized is not True or evidence.synthetic_only is not False:
            blockers.append("authorized_empirical_data_required")
    reported = [{k: v for k, v in m.items() if isinstance(k, str) and _metric(v)}
                if isinstance(m, dict) else {} for m in (candidate, baseline)]
    why = "候选达到预注册研究标准，待独立审核" if not blockers else "研究升级证据不足或指标退化"
    return UpgradeProposal(target, why, *reported, not blockers, blockers=tuple(blockers))


def write_proposal(p: UpgradeProposal, out_dir: Path) -> Path:
    """Store a research proposal for review."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"proposal_{p.target.replace('.', '_')}_{p.created_at[:10]}.json"
    path.write_text(json.dumps(asdict(p), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


PIPELINE_STAGES = ("collect", "deidentify", "research", "train", "test", "evaluate", "propose")

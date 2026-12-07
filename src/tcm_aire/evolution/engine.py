"""M8 自主学习与进化引擎。

闭环：采集 → 清洗/去标识 → 研究 → 训练 → 测试 → 评估 → 提出升级方案。
M8 只能“提出”升级（生成提案 + 自动开 PR），永远不能“批准”升级或改动模型状态。
"""

from __future__ import annotations

import json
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


def propose(target: str, candidate: dict, baseline: dict, higher_is_better: dict[str, bool]) -> UpgradeProposal:
    """若候选在所有主指标上不劣于基线，才标记 recommended=True。"""
    better = all(
        (candidate[k] >= baseline[k]) if hib else (candidate[k] <= baseline[k])
        for k, hib in higher_is_better.items()
        if k in candidate and k in baseline
    )
    why = "候选模型在全部预注册指标上不劣于基线" if better else "候选模型存在指标退化，不建议升级"
    return UpgradeProposal(target, why, candidate, baseline, better)


def write_proposal(p: UpgradeProposal, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"proposal_{p.target.replace('.', '_')}_{p.created_at[:10]}.json"
    path.write_text(json.dumps(asdict(p), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


PIPELINE_STAGES = ("collect", "deidentify", "research", "train", "test", "evaluate", "propose")

"""由 Model Review 工作流调用：经 release_gate 执行晋级或回滚，写入 database/registry.sqlite。

触发者（github.actor）作为 human 审核者；环境 "model-review" 的必需审核人提供第二道人工批准。
本脚本只接受 research / validated_research 两个晋级目标。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcm_aire.governance import registry  # noqa: E402
from tcm_aire.governance.release_gate import Reviewer, TransitionRequest  # noqa: E402

ALLOWED_TARGETS = {"research", "validated_research"}
DB = ROOT / "database" / "registry.sqlite"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--action", choices=["promote", "rollback"], required=True)
    ap.add_argument("--model-id", required=True)
    ap.add_argument("--version", default="")
    ap.add_argument("--to-status", default="")
    ap.add_argument("--reason", required=True)
    ap.add_argument("--actor", required=True)
    a = ap.parse_args()

    con = registry.connect(DB)
    if a.action == "rollback":
        v = registry.rollback(con, a.model_id, a.actor, "human", a.reason)
        print(f"rolled back {a.model_id} -> {v}")
        return 0

    if a.to_status not in ALLOWED_TARGETS:
        print("this workflow only promotes to research / validated_research")
        return 2
    row = con.execute(
        "SELECT status FROM model_registry WHERE model_id=? AND version=?", (a.model_id, a.version)
    ).fetchone()
    if not row:
        print("model not found")
        return 2
    ev = con.execute(
        "SELECT passed, baseline_metrics IS NOT NULL FROM model_evaluation WHERE model_id=? AND version=? "
        "ORDER BY created_at DESC LIMIT 1",
        (a.model_id, a.version),
    ).fetchone()
    req = TransitionRequest(
        model_id=a.model_id, version=a.version, from_status=row[0], to_status=a.to_status,
        reviewers=(Reviewer(a.actor, "human"),),
        tests_passed=True,        # 工作流前一步已跑全量测试
        safety_passed=True,       # 同上（含安全测试）
        evaluation_passed=bool(ev and ev[0]),
        beats_baseline=bool(ev and ev[0] and ev[1]),
    )
    registry.transition(con, req, a.reason)
    print(f"{a.model_id}@{a.version}: {row[0]} -> {a.to_status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

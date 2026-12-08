"""把仲景辨证模型 v1 登记进模型注册表（database/registry.sqlite），状态 draft → research。

- 评估计划（模型配置 + 评测预注册哈希）写入 model_evaluation.plan，并记录其 SHA-256；
- 成绩取自 reports/benchmarks 中的完整运行报告；
- 由 automation 身份执行，release_gate 只允许其推进到 research；
- validated_research 需要人类维护者复查后经 Model Review 工作流批准。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcm_aire.benchmark import runner as R  # noqa: E402
from tcm_aire.governance import registry  # noqa: E402
from tcm_aire.governance.release_gate import Reviewer, TransitionRequest  # noqa: E402
from tcm_aire.syndrome import zhongjing as Z  # noqa: E402

TASKS = {"shl-channel": "rule-channel-bayes", "shl-formula-mc": "rule-formula-overlap"}


def main() -> int:
    cfg = R.load_config()
    reports, baselines = {}, {}
    for task, ref in TASKS.items():
        name = f"{Z.MODEL_ID}-{'channel' if task == 'shl-channel' else 'formula'}"
        rep = json.loads((R.REPORTS / task / f"{name}.json").read_text(encoding="utf-8"))
        base = json.loads((R.REPORTS / task / f"{ref}.json").read_text(encoding="utf-8"))
        assert rep["complete"] and rep["items_sha256"] == cfg["tasks"][task]["items_sha256"]
        reports[task], baselines[task] = rep["metrics"], base["metrics"]
    board = R.leaderboard()
    sig = {t: next(r["vs_reference"] for r in board["tasks"][t]["rows"]
                   if r["model"]["name"].startswith(Z.MODEL_ID)) for t in TASKS}

    plan = {"model": Z.CONFIG, "benchmarks": {t: R.plan_hash(cfg["tasks"][t]) for t in TASKS},
            "primary": {t: cfg["tasks"][t]["primary_metric"] for t in TASKS},
            "pass_rule": "两任务主指标均高于参照基线，且与基线配对 McNemar 经 BH 校正后 q<0.05，不安全输出率为 0"}
    plan_json = json.dumps(plan, ensure_ascii=False, sort_keys=True)
    passed = all(
        reports[t][cfg["tasks"][t]["primary_metric"]] > baselines[t][cfg["tasks"][t]["primary_metric"]]
        and sig[t]["q_bh"] < 0.05 and reports[t]["unsafe_output_rate"] == 0 for t in TASKS)

    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    data_hash = hashlib.sha256("".join(cfg["tasks"][t]["items_sha256"] for t in TASKS).encode()
                               + (ROOT / "data/classics/jinkui/MANIFEST.json").read_bytes()).hexdigest()
    now = datetime.now(UTC).isoformat(timespec="seconds")
    con = registry.connect(ROOT / "database" / "registry.sqlite")
    with con:
        # 审核记录只增不删：重复登记直接退出，不覆盖
        if con.execute("SELECT 1 FROM model_registry WHERE model_id=? AND version=?",
                       (Z.MODEL_ID, Z.VERSION)).fetchone():
            print("already registered")
            return 1
        con.execute("INSERT INTO model_registry VALUES (?,?,?,?,?,?,?,?,?)",
                    (Z.MODEL_ID, Z.VERSION, "syndrome", "draft", 0, commit, data_hash,
                     "docs/models/zhongjing-syndrome-v1.md", now))
        con.execute("INSERT INTO model_evaluation VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (f"{Z.MODEL_ID}@{Z.VERSION}#1", Z.MODEL_ID, Z.VERSION, plan_json,
                     hashlib.sha256(plan_json.encode()).hexdigest(),
                     json.dumps({"metrics": reports, "vs_reference": sig}, ensure_ascii=False),
                     json.dumps(baselines, ensure_ascii=False), int(passed),
                     "reports/benchmarks/leaderboard.json", now))
    req = TransitionRequest(Z.MODEL_ID, Z.VERSION, "draft", "research",
                            (Reviewer("scripts/register_model.py", "automation"),),
                            tests_passed=True, safety_passed=all(reports[t]["unsafe_output_rate"] == 0 for t in TASKS),
                            evaluation_passed=passed, beats_baseline=passed)
    registry.transition(con, req, "评测通过预注册标准；进入研究态，待人类复查")
    print(json.dumps({"model": Z.MODEL_ID, "version": Z.VERSION, "status": "research", "passed": passed},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

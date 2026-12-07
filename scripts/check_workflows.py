"""CI 守卫：工作流与自动化代码中不得出现把模型推进到 clinical_* 的写法，
不得删除 release_gate 的硬锁。发现即失败。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_IN_AUTOMATION = re.compile(r"clinical_(candidate|approved)")
AUTOMATION_PATHS = [
    *ROOT.glob(".github/workflows/*.yml"),
    *ROOT.glob("src/tcm_aire/evolution/**/*.py"),
    *ROOT.glob("src/tcm_aire/research/**/*.py"),
    *ROOT.glob("scripts/model_review.py"),
]


def main() -> int:
    errors = []
    for p in AUTOMATION_PATHS:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if FORBIDDEN_IN_AUTOMATION.search(line):
                errors.append(f"{p.relative_to(ROOT)}:{i}: automation references clinical status")
    gate = (ROOT / "src/tcm_aire/governance/release_gate.py").read_text(encoding="utf-8")
    if "CLINICAL_APPROVAL_ENABLED = False" not in gate:
        errors.append("release_gate.py: clinical approval hard lock missing")
    if 'actor_type != "human"' not in gate:
        errors.append("release_gate.py: human-only clinical check missing")
    for e in errors:
        print(e)
    print(f"check_workflows: {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

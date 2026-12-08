"""用 M6 安全规则库审查仲景全部方剂，输出 reports/zhongjing/formula_safety_audit.json。

古籍原方中出现“十八反”等配伍，是历史文本事实与后世禁忌之间的张力（如甘遂半夏湯、赤丸），
本报告只做标注，供研究与专家讨论，不评价原方，也不构成用药建议。
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcm_aire.common.contracts import DISCLAIMER  # noqa: E402
from tcm_aire.safety.rules import audit  # noqa: E402


def main() -> int:
    rows = []
    for book, label in (("shanghanlun", "傷寒論"), ("jinkui", "金匱要略")):
        for line in (ROOT / f"data/classics/{book}/formulas.jsonl").read_text(encoding="utf-8").splitlines():
            f = json.loads(line)
            herbs = [h["herb"] for h in f["herbs"]]
            general, preg = audit(herbs), audit(herbs, ["pregnancy"])
            rows.append({
                "book": label, "formula": f["name_trad"], "herbs": herbs,
                "status": general["status"], "status_pregnancy": preg["status"],
                "incompatibility": [d for d in general["findings"] if d["type"] in ("十八反", "十九畏")],
                "regulatory": [d for d in general["findings"] if d["type"] == "監管與品種"],
                "pregnancy": sorted({d["herbs"][0] for d in preg["findings"] if d["type"] == "妊娠禁忌"}),
                "lower_grade_herbs": sorted({d["herbs"][0] for d in general["findings"] if d["type"] == "本經下品"}),
            })
    summary = {
        "formulas": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "status_pregnancy": dict(Counter(r["status_pregnancy"] for r in rows)),
        "with_eighteen_incompatible": sorted({r["formula"] for r in rows
                                              if any(d["type"] == "十八反" for d in r["incompatibility"])}),
        "with_nineteen_fear": sorted({r["formula"] for r in rows
                                      if any(d["type"] == "十九畏" for d in r["incompatibility"])}),
        "with_species_identification_note": sorted({r["formula"] for r in rows if r["regulatory"]}),
    }
    out = ROOT / "reports" / "zhongjing" / "formula_safety_audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"disclaimer": DISCLAIMER + " 古方中的禁忌配伍僅作標註，不評價原方，不構成用藥建議。",
                               "summary": summary, "formulas": rows}, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

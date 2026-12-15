"""泌尿男科专科模块 v0.1（研究态草稿，重点：前列腺相关的精浊、淋证）。

流程：四诊信息 → 证候要素（syndrome.elements，含泌尿补充词表）
      → 中医病名候选 → 证型评分（多候选 + 支持/反对证据）→ 治法 → 研究用参考方 → 红旗提示与古训警示。

输出只用于研究与评测，不构成诊断或处方（项目第 16 条）。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from ..common.case_schema import CaseInput
from ..common.contracts import Evidence, ModuleResult
from ..syndrome import elements as E

ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE = ROOT / "config" / "knowledge" / "urology.yaml"
MODEL_ID = "urology-specialty"
VERSION = "0.1.0"


@lru_cache(maxsize=1)
def knowledge() -> dict:
    return yaml.safe_load(KNOWLEDGE.read_text(encoding="utf-8"))


def diseases(terms: set[str]) -> list[dict]:
    out = []
    for name, d in knowledge()["diseases"].items():
        hit = [t for t in d["core"] if t in terms]
        ok = (len(hit) == len(d["core"])) if d.get("requires_all") else bool(hit)
        if ok:
            out.append({"disease": name, "matched": hit, "modern_reference": d["modern"]})
    return sorted(out, key=lambda x: -len(x["matched"]))


def syndromes(support: dict[str, float]) -> list[dict]:
    k = knowledge()
    thr = k["key_threshold"]
    rows = []
    for name, s in k["syndromes"].items():
        w = s["w"]
        score = sum(wt * support.get(el, 0.0) for el, wt in w.items()) / sum(w.values())
        missing = [el for el in s["key"] if support.get(el, 0.0) < thr]
        rows.append({
            "syndrome": name, "score": round(score, 3), "key_met": not missing,
            "supporting": {el: support[el] for el in w if support.get(el, 0.0) >= thr},
            "lacking": missing, "zhifa": s["zhifa"],
        })
    rows.sort(key=lambda r: (not r["key_met"], -r["score"]))
    total = sum(r["score"] for r in rows if r["key_met"]) or 1.0
    for r in rows:
        r["relative"] = round(r["score"] / total, 3) if r["key_met"] else 0.0
    return rows


def reference_formulas(top_syndromes: list[str], disease_names: list[str]) -> list[dict]:
    cautions = [c for c in knowledge()["classical_cautions"] if set(c["when_disease"]) & set(disease_names)]
    out = []
    for f in knowledge()["formulas"]:
        hit = [s for s in f["syndromes"] if s in top_syndromes]
        if hit:
            out.append({"formula": f["name"], "source": f["src"], "for": hit, "basis": f["basis"],
                        "in_database": f["in_db"], **({"caution": f["caution"]} if "caution" in f else {})})
    out.sort(key=lambda x: (min(top_syndromes.index(s) for s in x["for"]), not x["in_database"]))
    return out, [c["msg"] for c in cautions]


LEVELS = {"urgent": 0, "soon": 1, "check": 2}


def red_flags(terms: set[str]) -> list[dict]:
    out = []
    for r in knowledge()["red_flags"]:
        if set(r["any"]) & terms and (not r.get("with_any") or set(r["with_any"]) & terms):
            out.append({"level": r["level"], "msg": r["msg"]})
    return sorted(out, key=lambda x: LEVELS[x["level"]])


def run(case: CaseInput, top: int = 3) -> ModuleResult:
    res = E.infer(case)
    terms = set(res.recognized)
    dz = diseases(terms)
    sy = syndromes(res.support)
    lead = [r["syndrome"] for r in sy if r["key_met"]][:top]
    flags = red_flags(terms)
    if not res.recognized:                      # 无可识别证据：拒答而不是猜
        lead, sy = [], []
    formulas, cautions = reference_formulas(lead, [d["disease"] for d in dz])
    missing = case.missing_modalities
    outputs = {
        "red_flags": flags,                     # 安全门：先于证型与方证
        "urgent": any(f["level"] == "urgent" for f in flags),
        "modern_differential": knowledge()["modern_differential"],
        "diseases": dz,
        "syndromes": sy[:top + 2],
        "abstained": not lead,
        "zhifa": list(dict.fromkeys(z for r in sy if r["syndrome"] in lead for z in r["zhifa"])),
        "reference_formulas": formulas,
        "classical_cautions": cautions,
        "elements": dict(sorted(res.support.items(), key=lambda kv: -kv[1])),
        "missing_modalities": missing,
        "unrecognized": res.unrecognized,
        "status": "draft：权重未经专家审核，仅供研究",
        "disclaimer": knowledge()["disclaimer"],
    }
    ev = [Evidence("rule", f"{r['syndrome']}:{el}", v) for r in sy[:top] for el, v in r["supporting"].items()]
    return ModuleResult(module="specialty.urology", version=VERSION, outputs=outputs, evidence=ev,
                        uncertainty=round(0.25 * len(missing) + (0.5 if not lead else 0.0), 3))

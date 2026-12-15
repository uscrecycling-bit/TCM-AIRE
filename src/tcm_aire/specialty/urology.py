"""泌尿男科专科模块 v0.2（研究态草稿，重点：前列腺相关的精浊、淋证）。

流程（安全门在前）：
  四诊信息 → 证候要素（通用词表 + 泌尿补充词表，显式传入）
  → 红旗分级：urgent 命中即返回 EMERGENCY，只给就医提示，不输出任何辨证与方证
  → 病名候选 → 证型多标签评分（先验加权平均，不是概率）→ 治法
  → 研究用参考方（逐方经 M6 药物规则检查；后世方组成未入库，标为未验证）
  → 古训约束（第 84 条：含麻黄发汗方降权）。

输出只用于研究与评测，不构成诊断或处方（项目第 16 条）。

uncertainty ∈ [0, 1]：0.25 × 缺失诊法数 + 0.5（无成立证型时），上限 1；表示信息缺失程度，不是错误概率。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from ..common.case_schema import CaseInput
from ..common.contracts import Evidence, ModuleRequest, ModuleResult, SafetyReport, SafetyStatus
from ..formula import zhifa as Zf
from ..safety.engine import EMERGENCY_MESSAGE
from ..safety.rules import default_engine, normalize
from ..syndrome import elements as E

ROOT = Path(__file__).resolve().parents[3]
KNOWLEDGE = ROOT / "config" / "knowledge" / "urology.yaml"
MODULE = "specialty.urology"
MODEL_ID = "urology-specialty"
VERSION = "0.2.0"
EXTRA = (E.URO_LEXICON,)
LEVELS = {"urgent": 0, "soon": 1, "check": 2}
_RANK = {SafetyStatus.PASS: 0, SafetyStatus.WARN: 1, SafetyStatus.BLOCK: 2, SafetyStatus.EMERGENCY: 3}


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
    """多标签证型评分。score 为先验加权平均（非概率）；key_met 要求全部关键要素过阈值。"""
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
    return rows


def red_flags(terms: set[str]) -> list[dict]:
    out = []
    for r in knowledge()["red_flags"]:
        if set(r["any"]) & terms and (not r.get("with_any") or set(r["with_any"]) & terms):
            out.append({"level": r["level"], "msg": r["msg"]})
    return sorted(out, key=lambda x: LEVELS[x["level"]])


def reference_formulas(lead: list[str], disease_names: list[str]) -> tuple[list[dict], list[str], SafetyReport]:
    """研究用参考方。库内方逐方经 M6 药物规则检查（BLOCK 剔除，WARN 标注）；
    古训约束命中的方降权并说明；后世方组成未入库，标为未验证。"""
    k = knowledge()
    cautions = [c for c in k["classical_cautions"] if set(c["when_disease"]) & set(disease_names)]
    engine = default_engine()
    db = Zf.formulas()
    rows, findings, worst = [], [], SafetyStatus.PASS
    for f in k["formulas"]:
        hit = [s for s in f["syndromes"] if s in lead]
        if not hit:
            continue
        row = {"formula": f["name"], "source": f["src"], "for": hit, "basis": f["basis"],
               "in_database": f["in_db"], "verified_composition": f["in_db"], "deprioritized": []}
        if "caution" in f:
            row["caution"] = f["caution"]
        if f["in_db"]:
            herbs = db.get(f["name"], [])
            rep = engine.check_herbs(normalize(herbs))
            if rep.status is SafetyStatus.BLOCK:
                findings += [f"blocked:{f['name']}:{x}" for x in rep.findings]
                continue
            if rep.findings:
                row["safety_findings"] = list(rep.findings)
                worst = max(worst, rep.status, key=_RANK.get)
                findings += [f"{f['name']}:{x}" for x in rep.findings]
            for c in cautions:
                if set(c["herbs"]) & normalize(herbs):
                    row["deprioritized"].append(c["msg"])
        else:
            row["note"] = "後世方，組成未入庫，非已驗證方證"
        rows.append(row)
    rows.sort(key=lambda x: (bool(x["deprioritized"]), min(lead.index(s) for s in x["for"]), not x["in_database"]))
    return rows, [c["msg"] for c in cautions], SafetyReport(worst, tuple(["m6:herb_rules_checked", *findings]))


def _emergency(flags: list[dict], terms: set[str]) -> ModuleResult:
    urgent = [f["msg"] for f in flags if f["level"] == "urgent"]
    return ModuleResult(
        module=MODULE, version=VERSION,
        outputs={"message": EMERGENCY_MESSAGE, "red_flags": urgent, "safety_state": "EMERGENCY"},
        safety=SafetyReport(SafetyStatus.EMERGENCY, tuple(f"red_flag:{m}" for m in urgent)),
        uncertainty=None,
    )


def run(case: CaseInput, top: int = 3) -> ModuleResult:
    res = E.infer(case, EXTRA)
    terms = set(res.recognized)
    flags = red_flags(terms)
    if any(f["level"] == "urgent" for f in flags):
        return _emergency(flags, terms)                       # 安全门：急症直接返回，fail-closed
    general = default_engine().check_symptoms(terms)          # 通用急症红旗（譫語、厥逆等）
    if general.status is SafetyStatus.EMERGENCY:
        return _emergency([{"level": "urgent", "msg": x} for x in general.findings], terms)

    dz = diseases(terms)
    sy = syndromes(res.support) if res.recognized else []
    lead = [r["syndrome"] for r in sy if r["key_met"]][:top]
    formulas, cautions, safety = reference_formulas(lead, [d["disease"] for d in dz]) if lead else ([], [], SafetyReport(SafetyStatus.PASS, ("m6:herb_rules_checked",)))
    missing = case.missing_modalities
    outputs = {
        "safety_state": safety.status.value.upper(),
        "red_flags": flags,
        "modern_differential": knowledge()["modern_differential"],
        "diseases": dz,
        "abstained": not lead,
        "syndromes": sy[:top + 2],
        "score_note": "证型分数为先验加权平均，不是概率；多个证型可同时成立。",
        "zhifa": list(dict.fromkeys(z for r in sy if r["syndrome"] in lead for z in r["zhifa"])),
        "reference_formulas": formulas,
        "classical_cautions": cautions,
        "elements": dict(sorted(res.support.items(), key=lambda kv: -kv[1])),
        "missing_modalities": missing,
        "unrecognized": res.unrecognized,
        "status": "draft：权重未经专家审核，仅供研究",
        "disclaimer": knowledge()["disclaimer"],
    }
    src = knowledge()["sources"]["project_prior"]["source_id"]
    ev = [Evidence("rule", f"{src}:{r['syndrome']}:{el}", v) for r in sy[:top] for el, v in r["supporting"].items()]
    unc = min(1.0, 0.25 * len(missing) + (0.5 if not lead else 0.0))
    return ModuleResult(module=MODULE, version=VERSION, outputs=outputs, evidence=ev,
                        uncertainty=round(unc, 3), safety=safety)


def handle(request: ModuleRequest) -> ModuleResult:
    """统一契约适配：request.inputs = {"case": CaseInput 字典, "top": 可选}。"""
    if request.module != MODULE:
        raise ValueError(f"wrong module: {request.module}")
    return run(CaseInput.from_dict(request.inputs["case"]), int(request.inputs.get("top", 3)))

"""证候要素辨证 v1（研究态草稿）：四诊信息 → 病性 + 病位 → 证型描述。

方法：每条表现按词表权重支持若干证候要素；同一要素的多条证据用 noisy-OR 合并
（support = 1 − Π(1 − w)），因此证据越多越接近 1，但不会超过 1。
- 未采集的诊法不计为阴性；输出注明缺失诊法；
- 已知局限：noisy-OR 只累加支持证据，不处理相反证据（如苔白与热象并见时不会互相抵消）；
- 词表权重为未经专家审核的先验（config/lexicon/symptoms_zabing.yaml），只能用于研究。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from ..common.case_schema import FOUR_EXAMS, CaseInput
from ..common.contracts import Evidence, ModuleResult

ROOT = Path(__file__).resolve().parents[3]
LEXICON = ROOT / "config" / "lexicon" / "symptoms_zabing.yaml"
VERSION = "0.1.0"
MODEL_ID = "zabing-elements"

NATURE = ("熱", "濕", "寒", "氣虛", "陽虛", "陰虛", "血虛", "血瘀", "氣滯", "水飲", "表")
LOCATION = ("脾", "腎", "肝膽", "大腸", "膀胱", "精室", "胃", "肺", "心", "下焦", "半表半裏")
THRESHOLD = 0.5


@dataclass
class Lexicon:
    alias_to_term: dict[str, str]
    term_weights: dict[str, dict[str, float]]
    tongue: dict[str, dict[str, float]]
    pulse: dict[str, dict[str, float]]


URO_LEXICON = ROOT / "config" / "lexicon" / "symptoms_urology.yaml"   # 专科补充词表，由专科模块显式传入


@lru_cache(maxsize=8)
def lexicon(extra: tuple[Path, ...] = ()) -> Lexicon:
    """通用词表；专科模块通过 extra 显式叠加补充词表（同名术语、同一别名以后者为准）。
    默认不叠加任何专科词表，保证通用模型行为不受专科改动影响。"""
    a2t, tw, tongue, pulse = {}, {}, {}, {}
    for path in (LEXICON, *extra):
        d = yaml.safe_load(path.read_text(encoding="utf-8"))
        for t in d.get("terms", []):
            tw[t["zh"]] = t["w"]
            for a in [t["zh"], *t.get("aliases", [])]:
                a2t[a] = t["zh"]
        tongue.update(d.get("tongue") or {})
        pulse.update(d.get("pulse") or {})
    return Lexicon(a2t, tw, tongue, pulse)


def alias_collisions(extra: tuple[Path, ...]) -> dict[str, tuple[str, str]]:
    """列出补充词表把通用词表中同一别名改指到不同术语的情况：{别名: (原术语, 新术语)}。"""
    base = lexicon()
    merged = lexicon(extra)
    return {a: (base.alias_to_term[a], t) for a, t in merged.alias_to_term.items()
            if a in base.alias_to_term and base.alias_to_term[a] != t}


NEGATORS = ("沒有", "没有", "否認", "否认", "無", "无", "沒", "没", "未", "不")


def _narrative_hits(text: str, aliases: list[str]) -> list[tuple[int, str]]:
    """最长优先、不重叠匹配，返回 (位置, 别名)。"""
    taken = [False] * len(text)
    hits = []
    for t in sorted(set(aliases), key=len, reverse=True):
        start = 0
        while (k := text.find(t, start)) != -1:
            if not any(taken[k:k + len(t)]):
                taken[k:k + len(t)] = [True] * len(t)
                hits.append((k, t))
            start = k + 1
    return sorted(hits)


def _negated(text: str, k: int) -> bool:
    """别名前紧邻否定词（如“无发热”“没有尿痛”）视为否定。词表中显式列出的否定式（如“不渴”）作为整体匹配，不受影响。"""
    return any(text[max(0, k - len(n)):k] == n for n in NEGATORS)


@dataclass
class ElementResult:
    support: dict[str, float]
    evidence: dict[str, list[tuple[str, float]]] = field(default_factory=dict)
    recognized: list[str] = field(default_factory=list)
    unrecognized: list[str] = field(default_factory=list)


def findings_of(case: CaseInput, extra: tuple[Path, ...] = ()) -> tuple[list[tuple[str, float]], list[str]]:
    """把病例中的问/望/闻所见与叙述文本映射到词表术语。返回 [(术语, 强度)], 未识别项。
    结构化记录为否定的术语，不会再被叙述文本重新引入为阳性；叙述中带否定词的表现不计。"""
    lx = lexicon(extra)
    out, unknown, negated = {}, [], set()
    for f in [*case.inquiry, *case.inspection, *case.listening]:
        term = lx.alias_to_term.get(f.term)
        if term is None:
            unknown.append(f.term)
            continue
        if f.negated:
            negated.add(term)
        else:
            out[term] = max(out.get(term, 0.0), (f.severity / 3) if f.severity is not None else 1.0)
    if case.narrative:
        for k, alias in _narrative_hits(case.narrative, list(lx.alias_to_term)):
            term = lx.alias_to_term[alias]
            if _negated(case.narrative, k):
                negated.add(term)
                continue
            if term not in negated:
                out.setdefault(term, 1.0)
    return list(out.items()), unknown


def infer(case: CaseInput, extra: tuple[Path, ...] = ()) -> ElementResult:
    lx = lexicon(extra)
    miss = 1.0
    remain: dict[str, float] = {}
    evidence: dict[str, list[tuple[str, float]]] = {}

    def add(src: str, weights: dict[str, float], strength: float = 1.0) -> None:
        for el, w in weights.items():
            remain[el] = remain.get(el, 1.0) * (1 - w * strength)
            evidence.setdefault(el, []).append((src, round(w * strength, 2)))

    found, unknown = findings_of(case, extra)
    for term, s in found:
        add(term, lx.term_weights[term], s)
    recognized = [t for t, _ in found]
    for code in dict.fromkeys(case.tongue):          # 去重：同一舌象编码只计一次
        if code in lx.tongue:
            add(code, lx.tongue[code])
            recognized.append(code)
        else:
            unknown.append(code)
    for p in dict.fromkeys(case.pulse):              # 去重：同一脉象只计一次
        if p in lx.pulse:
            add(f"脈{p}", lx.pulse[p])
            recognized.append(f"脈{p}")
        else:
            unknown.append(f"脈{p}")
    del miss
    support = {el: round(1 - r, 3) for el, r in remain.items()}
    return ElementResult(support, evidence, recognized, unknown)


def describe(res: ElementResult) -> dict:
    """把证候要素组合成可读的证型描述。"""
    s = res.support
    nat = sorted([e for e in NATURE if s.get(e, 0) >= THRESHOLD], key=lambda e: -s[e])
    loc = sorted([e for e in LOCATION if s.get(e, 0) >= THRESHOLD], key=lambda e: -s[e])
    parts = []
    if s.get("濕", 0) >= THRESHOLD and s.get("熱", 0) >= THRESHOLD:
        lower = [x for x in ("大腸", "膀胱", "精室") if x in loc] or (["下焦"] if "下焦" in loc else [])
        parts.append(("濕熱下注" if lower else "濕熱") + (f"（{'、'.join(lower)}）" if lower else ""))
        parts.append("濕重於熱" if s["濕"] - s["熱"] > 0.05 else ("熱重於濕" if s["熱"] - s["濕"] > 0.05 else "濕熱並重"))
    for deficient, organ, name in (("氣虛", "脾", "脾氣虛"), ("陽虛", "腎", "腎陽虛"), ("陰虛", "腎", "腎陰虛")):
        if s.get(deficient, 0) >= THRESHOLD and s.get(organ, 0) >= THRESHOLD:
            parts.append(name)
    if s.get("脾", 0) >= THRESHOLD and s.get("濕", 0) >= THRESHOLD and "脾氣虛" not in parts:
        parts.append("脾虛濕盛")
    for el, name in (("血瘀", "兼血瘀"), ("氣滯", "兼氣滯"), ("陰虛", "兼陰虛傾向"), ("半表半裏", "少陽（半表半裏）")):
        core = el if el != "半表半裏" else "少陽"
        if s.get(el, 0) >= THRESHOLD and not any(core in p for p in parts):
            parts.append(name)
    return {"pattern": "、".join(parts) or "證據不足", "nature": nat, "location": loc}


def run(case: CaseInput) -> ModuleResult:
    res = infer(case)
    desc = describe(res)
    missing = [m for m in FOUR_EXAMS if m not in case.modalities]
    total = len(res.recognized) + len(res.unrecognized)
    coverage = len(res.recognized) / total if total else 0.0
    outputs = {"pattern": desc["pattern"], "nature": desc["nature"], "location": desc["location"],
               "support": dict(sorted(res.support.items(), key=lambda kv: -kv[1])),
               "missing_modalities": missing, "coverage": round(coverage, 3),
               "unrecognized": res.unrecognized,
               "status": "draft：权重未经专家审核，仅供研究"}
    if missing:
        outputs["note"] = f"缺少{'、'.join(missing)}診，證候判斷的確定性降低。"
    ev = [Evidence("rule", f"{el}<-{src}", w) for el, items in res.evidence.items() for src, w in items]
    return ModuleResult(module="syndrome", version=VERSION, outputs=outputs, evidence=ev,
                        uncertainty=round(1 - coverage + 0.25 * len(missing), 3))

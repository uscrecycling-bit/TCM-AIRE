"""辨证 → 治法 → 选方（研究态）。

1. 证候要素（elements.infer）→ 治法向量（config/knowledge/zhifa.yaml: element_to_zhifa）
2. 方剂 → 治法向量（由组成药物的功效叠加，药名先经 herb_aliases 规范化）
3. 治法匹配度 = 两个向量的余弦相似度 × 方中已知功效药物的比例（功效不明的药多，匹配度打折）
4. 峻药闸门：方中含破血逐瘀、峻下逐水、大毒温阳药，而病例没有对应的强证据 → 该方排除

权重全部为未经专家审核的先验。输出只是研究用的方剂排序，不构成处方。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from ..knowledge.load_zhongjing import alias_map, canonical

ROOT = Path(__file__).resolve().parents[3]
ZHIFA = ROOT / "config" / "knowledge" / "zhifa.yaml"
DIMS = ("清熱", "利濕", "健脾", "補氣", "溫陽", "滋陰", "養血", "活血", "破血逐瘀", "逐水", "瀉下", "解表",
        "和解", "理氣", "化痰飲", "安神", "收澀")


@lru_cache(maxsize=1)
def knowledge() -> dict:
    return yaml.safe_load(ZHIFA.read_text(encoding="utf-8"))


def _vec(d: dict[str, float]) -> np.ndarray:
    return np.array([d.get(k, 0.0) for k in DIMS], dtype=float)


def case_zhifa(support: dict[str, float]) -> np.ndarray:
    v = np.zeros(len(DIMS))
    for el, s in support.items():
        v += s * _vec(knowledge()["element_to_zhifa"].get(el, {}))
    return v


@lru_cache(maxsize=1)
def formulas() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    amap = alias_map()
    for book in ("shanghanlun", "jinkui"):
        for line in (ROOT / f"data/classics/{book}/formulas.jsonl").read_text(encoding="utf-8").splitlines():
            f = json.loads(line)
            out.setdefault(f["name_trad"], [canonical(h["herb"], amap) for h in f["herbs"]])
    return out


def formula_zhifa(herbs: list[str]) -> np.ndarray:
    fn = knowledge()["herb_function"]
    v = np.zeros(len(DIMS))
    for h in herbs:
        v += _vec(fn.get(h, {}))
    return v


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(a @ b / (na * nb)) if na and nb else 0.0


def harsh_block(herbs: list[str], support: dict[str, float]) -> list[str]:
    """返回阻断原因（空列表 = 通过）。"""
    reasons = []
    for group, rule in knowledge()["harsh_herbs"].items():
        hit = [h for h in herbs if h in rule["herbs"]]
        if hit:
            unmet = {el: need for el, need in rule["requires"].items() if support.get(el, 0) < need}
            if unmet:
                reasons.append(f"{group}（{'、'.join(hit)}）缺少相應強證據：" +
                               "、".join(f"{el}≥{need}" for el, need in unmet.items()))
    return reasons


def rank(support: dict[str, float], candidates: list[str] | None = None, top: int = 5) -> dict:
    cz = case_zhifa(support)
    fs = formulas()
    rows, excluded = [], []
    for name in candidates or list(fs):
        herbs = fs.get(name, [])
        if not herbs:
            continue
        block = harsh_block(herbs, support)
        if block:
            excluded.append({"formula": name, "reason": block})
            continue
        known = sum(1 for h in herbs if h in knowledge()["herb_function"]) / len(herbs)
        rows.append({"formula": name, "zhifa_match": round(cosine(cz, formula_zhifa(herbs)) * known, 3),
                     "herb_function_coverage": round(known, 2), "herbs": herbs})
    rows.sort(key=lambda r: -r["zhifa_match"])
    top_dims = [DIMS[i] for i in np.argsort(-cz)[:3] if cz[i] > 0]
    return {"case_zhifa": top_dims, "ranked": rows[:top], "excluded_harsh": excluded,
            "disclaimer": "研究用方劑排序，不構成處方；須經 M6 安全過濾與執業中醫師判斷。"}

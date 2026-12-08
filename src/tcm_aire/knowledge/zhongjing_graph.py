"""张仲景知识图谱：从知识库（load_zhongjing）构建，导出 JSON / CSV，并做配伍与方证统计分析。

节点类型：book 书 · chapter 篇 · channel 六经 · clause 条文 · formula 方剂 · herb 药物（规范名）·
         finding 四诊所见（症状/脉象/舌象）· bencao 本经条目
边类型：  IN_BOOK · IN_CHAPTER · IN_CHANNEL · HAS_FINDING · USES_FORMULA(主之/宜/與/可與/不可與/屬/提及)
         · CONTAINS(剂量原文) · BENCAO(本经对照，含 certainty)

用法：python -m tcm_aire.knowledge.zhongjing_graph [输出目录，默认 data/graph]
图谱只用于研究：方证与配伍统计反映的是古籍文本中的共现，不等于现代疗效证据。
"""

from __future__ import annotations

import csv
import json
import math
import sqlite3
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from ..common.contracts import DISCLAIMER
from ..governance.registry import connect
from ..math import graph as G
from .load_zhongjing import load_all

ROOT = Path(__file__).resolve().parents[3]
ZHONGJING_BOOKS = ("傷寒論", "金匱要略")
POSITIVE = ("主之", "宜", "與", "可與")


def build(con: sqlite3.Connection) -> dict:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def node(nid: str, ntype: str, label: str, **attrs) -> str:
        nodes.setdefault(nid, {"id": nid, "type": ntype, "label": label, **attrs})
        return nid

    def edge(src: str, dst: str, etype: str, **attrs) -> None:
        edges.append({"source": src, "target": dst, "type": etype, **attrs})

    q = ",".join("?" * len(ZHONGJING_BOOKS))
    for cid, book, no, chapter, channel, text in con.execute(
            f"SELECT clause_id, book, clause_no, chapter, channel, text_simp FROM classic_clause WHERE book IN ({q})",
            ZHONGJING_BOOKS):
        node(cid, "clause", f"{book}·{no}", book=book, text_simp=text)
        edge(cid, node(f"book:{book}", "book", book), "IN_BOOK")
        edge(cid, node(f"chapter:{book}:{chapter}", "chapter", chapter, book=book), "IN_CHAPTER")
        if channel:
            edge(cid, node(f"channel:{channel}", "channel", channel), "IN_CHANNEL")

    clause_ids = {n for n, v in nodes.items() if v["type"] == "clause"}
    for cid, tid, ftype, zh, simp in con.execute(
            "SELECT cf.clause_id, cf.term_id, cf.finding_type, t.name_zh, t.name_zh_simp "
            "FROM clause_finding cf JOIN term t USING(term_id)"):
        if cid in clause_ids:
            edge(cid, node(tid, "finding", simp or zh, finding_type=ftype, trad=zh), "HAS_FINDING")

    for cid, fid, rel, zh, simp in con.execute(
            "SELECT cf.clause_id, cf.formula_id, cf.relation, t.name_zh, t.name_zh_simp "
            "FROM clause_formula cf JOIN term t ON t.term_id = cf.formula_id"):
        if cid in clause_ids:
            edge(cid, node(fid, "formula", simp or zh, trad=zh), "USES_FORMULA", relation=rel)

    for fid, fzh, fsimp, hid, hzh, hsimp, dose, src, nature, flavor in con.execute(
            "SELECT fh.formula_id, ft.name_zh, ft.name_zh_simp, fh.herb_id, ht.name_zh, ht.name_zh_simp, "
            "fh.dose_text, fh.source_id, h.nature, h.flavor FROM formula_herb fh "
            "JOIN term ft ON ft.term_id = fh.formula_id JOIN term ht ON ht.term_id = fh.herb_id "
            "JOIN herb h ON h.herb_id = fh.herb_id"):
        node(fid, "formula", fsimp or fzh, trad=fzh)
        node(hid, "herb", hsimp or hzh, trad=hzh, nature=nature, flavor=flavor)
        edge(fid, hid, "CONTAINS", dose_text=dose, source_id=src)

    for hid, bid, cert, bname, grade, nature in con.execute(
            "SELECT hb.herb_id, hb.bencao_id, hb.certainty, b.name_simp, b.grade, b.nature "
            "FROM herb_bencao hb JOIN bencao_drug b USING(bencao_id)"):
        if hid in nodes:
            edge(hid, node(bid, "bencao", bname, grade=grade, nature=nature), "BENCAO", certainty=cert)

    return {"nodes": list(nodes.values()), "edges": edges}


def analyze(g: dict, top: int = 20) -> dict:
    """配伍与方证统计。"""
    label = {n["id"]: n["label"] for n in g["nodes"]}
    ntype = {n["id"]: n["type"] for n in g["nodes"]}
    formula_herbs: dict[str, set[str]] = defaultdict(set)
    for e in g["edges"]:
        if e["type"] == "CONTAINS":
            formula_herbs[e["source"]].add(e["target"])
    tx = [hs for hs in formula_herbs.values() if hs]
    herb_freq = Counter(h for hs in tx for h in hs)
    rules = G.association_rules(tx, min_support=0.03, min_confidence=0.5)
    pairs = G.cooccurrence(tx)
    n = len(tx)

    def pmi(a: str, b: str, c: int) -> float:
        return math.log2((c / n) / ((herb_freq[a] / n) * (herb_freq[b] / n)))

    top_pairs = sorted(((a, b, c) for (a, b), c in pairs.items() if c >= 5),
                       key=lambda x: (-x[2], -pmi(*x)))[:top]

    # 方族：与“基础方”组成的 Jaccard 相似度 ≥ 0.5 的方剂归为一族
    def jac(a: set, b: set) -> float:
        return len(a & b) / len(a | b) if a | b else 0.0

    referenced = {e["target"] for e in g["edges"] if e["type"] == "USES_FORMULA" and e["relation"] in POSITIVE}
    bases = [f for f, hs in sorted(formula_herbs.items(), key=lambda kv: len(kv[1]))
             if 3 <= len(hs) <= 6 and f in referenced]          # 基础方须在条文中被正向引用
    families: dict[str, list[str]] = {}
    for base in bases:
        members = [f for f, hs in formula_herbs.items()
                   if f != base and formula_herbs[base] <= hs and jac(formula_herbs[base], hs) >= 0.5]
        if len(members) >= 3:
            families[base] = members
    # 去掉被更大方族包含的基础方
    families = {b: m for b, m in families.items()
                if not any(b in m2 and len(m2) >= len(m) for b2, m2 in families.items() if b2 != b)}

    # 方证：症状/脉/舌 → 方剂（只看正向方证关系，lift 排序）
    clause_findings: dict[str, set[str]] = defaultdict(set)
    clause_formulas: dict[str, set[str]] = defaultdict(set)
    for e in g["edges"]:
        if e["type"] == "HAS_FINDING":
            clause_findings[e["source"]].add(e["target"])
        elif e["type"] == "USES_FORMULA" and e["relation"] in POSITIVE:
            clause_formulas[e["source"]].add(e["target"])
    linked = [c for c in clause_formulas if clause_findings[c]]
    f_cnt = Counter(f for c in linked for f in clause_formulas[c])
    s_cnt = Counter(s for c in linked for s in clause_findings[c])
    fs_cnt = Counter((s, f) for c in linked for s in clause_findings[c] for f in clause_formulas[c])
    m = len(linked)
    sym_formula = sorted(
        ({"finding": label[s], "formula": label[f], "clauses": k,
          "lift": round(k * m / (s_cnt[s] * f_cnt[f]), 2)} for (s, f), k in fs_cnt.items() if k >= 3),
        key=lambda r: (-r["lift"], -r["clauses"]))[:top]

    nature_mix = Counter(n.get("nature") or "未載" for n in g["nodes"] if n["type"] == "herb")
    return {
        "disclaimer": DISCLAIMER + " 统计反映古籍文本中的共现，不等于现代疗效证据。",
        "graph_size": {"nodes": len(g["nodes"]), "edges": len(g["edges"]),
                       **Counter(n["type"] for n in g["nodes"])},
        "formulas_with_composition": n,
        "top_herbs": [{"herb": label[h], "formulas": c, "share": round(c / n, 3)} for h, c in herb_freq.most_common(top)],
        "top_herb_pairs": [{"pair": [label[a], label[b]], "formulas": c, "pmi": round(pmi(a, b, c), 2)}
                           for a, b, c in top_pairs],
        "association_rules": [{"if": label[r["antecedent"]], "then": label[r["consequent"]],
                               "support": round(r["support"], 3), "confidence": round(r["confidence"], 3),
                               "lift": round(r["lift"], 2)} for r in rules[:top]],
        "formula_families": {label[b]: sorted(label[x] for x in mm) for b, mm in
                             sorted(families.items(), key=lambda kv: -len(kv[1]))},
        "finding_formula_associations": sym_formula,
        "herb_nature_distribution_bencao": dict(nature_mix.most_common()),
        "degree_top_formulas_by_clauses": [{"formula": label[f], "clauses": c} for f, c in f_cnt.most_common(top)],
        "_types": dict(Counter(ntype.values())),
    }


def export(g: dict, out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = {"json": out / "zhongjing_graph.json", "nodes": out / "zhongjing_nodes.csv",
             "edges": out / "zhongjing_edges.csv"}
    paths["json"].write_text(json.dumps(g, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    with paths["nodes"].open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["id", "type", "label"])
        w.writerows([n["id"], n["type"], n["label"]] for n in g["nodes"])
    with paths["edges"].open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["source", "target", "type", "relation_or_dose"])
        w.writerows([e["source"], e["target"], e["type"], e.get("relation") or e.get("dose_text") or ""]
                    for e in g["edges"])
    return paths


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else ROOT / "data" / "graph"
    con = connect(":memory:")
    load_all(con)
    g = build(con)
    export(g, out)
    rep = analyze(g)
    rdir = ROOT / "reports" / "zhongjing"
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / "graph_analysis.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(rep["graph_size"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

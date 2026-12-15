"""从 data/safety/*.yaml 构建 M6 安全规则库。

- 十八反（contraindicated → 阻断）、十九畏（avoid → 警告）、妊娠禁忌（avoid → 阻断 / caution → 警告）
- 现代监管（含马兜铃酸药材：禁用/处方管理）与品种鉴别提示
- 本经下品“多毒，不可久服”（caution → 警告）

输入药名先经 herb_aliases 规范化（“防巳”→“防己”），再按规则的 members 匹配。
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from ..knowledge.load_zhongjing import alias_map, canonical
from .engine import HerbRule, PairRule, PopulationRule, SafetyEngine

ROOT = Path(__file__).resolve().parents[3]
SAFETY = ROOT / "data" / "safety"
BENCAO = ROOT / "data" / "classics" / "bencao" / "drugs.jsonl"
RED_FLAGS = ("譫語", "鄭聲", "直視", "循衣摸床", "不識人", "發狂", "如狂", "厥逆", "手足厥冷", "手足厥寒",
             "四逆", "汗出不止", "便膿血", "下血")


@dataclass(frozen=True)
class RuleSet:
    pair: tuple[PairRule, ...]
    population: tuple[PopulationRule, ...]
    herb: tuple[HerbRule, ...]


def _members(entry: dict | str, extra_key: str | None = None, parent: dict | None = None) -> list[str]:
    if isinstance(entry, str):
        names = [entry]
        if parent and extra_key and parent.get(extra_key):
            names = list(parent[extra_key])
        return names
    return list(entry.get("members") or [entry["name"]])


@lru_cache(maxsize=1)
def load_ruleset() -> RuleSet:
    cl = yaml.safe_load((SAFETY / "rules_classical.yaml").read_text(encoding="utf-8"))
    rg = yaml.safe_load((SAFETY / "rules_regulatory.yaml").read_text(encoding="utf-8"))
    pairs: list[PairRule] = []
    for r in cl["eighteen_incompatible"]:
        for a in _members(r["a"]):
            for b_entry in r["b"]:
                for b in _members(b_entry):
                    pairs.append(PairRule(r["rule_id"], "十八反", a, b, "contraindicated", r["source"]))
    for r in cl["nineteen_fear"]:
        for a in (r.get("a_members") or [r["a"]]):
            for b in (r.get("b_members") or [r["b"]]):
                pairs.append(PairRule(r["rule_id"], "十九畏", a, b, "avoid", "yijing_xiaoxue"))

    preg = cl["pregnancy"]
    pop = [PopulationRule(f"PREG-{i:02d}", h, "pregnancy", sev, preg["source"])
           for sev in ("avoid", "caution") for i, h in enumerate(preg[sev], 1)]

    herb: list[HerbRule] = []
    for r in rg["rules"]:
        for h in r.get("members") or [r["herb"]]:
            herb.append(HerbRule(r["rule_id"], "監管與品種", h, r["severity"], r["finding"], r["source"]))
    # 本经下品：本经名 → 规范名（经 herb_aliases 反查）
    amap = alias_map()
    reverse: dict[str, set[str]] = {}
    for a in amap.values():
        if a["bencao"]:
            reverse.setdefault(a["bencao"], set()).add(a["canonical"])
    lower = cl["bencao_lower_grade"]
    for line in BENCAO.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        if d["grade"] == "下品":
            for name in {d["name_trad"], *reverse.get(d["name_trad"], set())}:
                herb.append(HerbRule(f"BC-{d['bencao_id']}", "本經下品", name, lower["severity"],
                                     "本經下品：多毒，不可久服（歷史分類）", lower["source"]))
    return RuleSet(tuple(pairs), tuple(pop), tuple(herb))


def default_engine() -> SafetyEngine:
    rs = load_ruleset()
    return SafetyEngine(rs.pair, rs.population, RED_FLAGS, rs.herb)


def normalize(herbs: Iterable[str]) -> set[str]:
    """把底本写法规范化，并保留原写法（规则的 members 可能写的是任一种）。"""
    amap = alias_map()
    out: set[str] = set()
    for h in herbs:
        out |= {h, canonical(h, amap)}
    return out


def audit(herbs: Iterable[str], populations: Iterable[str] = ()) -> dict:
    """对一组药物做安全审查，返回状态与命中的规则明细。"""
    eng = default_engine()
    hs = normalize(herbs)
    rep = eng.check_herbs(hs, populations)
    rs = load_ruleset()
    details = []
    for r in rs.pair:
        if r.herb_a in hs and r.herb_b in hs:
            details.append({"rule_id": r.rule_id, "type": r.rule_type, "herbs": [r.herb_a, r.herb_b],
                            "severity": r.severity})
    for r in rs.population:
        if r.herb in hs and r.population in set(populations):
            details.append({"rule_id": r.rule_id, "type": "妊娠禁忌", "herbs": [r.herb], "severity": r.severity})
    for r in rs.herb:
        if r.herb in hs:
            details.append({"rule_id": r.rule_id, "type": r.rule_type, "herbs": [r.herb], "severity": r.severity,
                            "finding": r.finding})
    uniq = {json.dumps(d, ensure_ascii=False, sort_keys=True): d for d in details}
    return {"status": rep.status.value, "findings": list(uniq.values())}


def load_into_db(con) -> int:
    """把规则写入 herb_contraindication（需先 load_zhongjing.load_all 建好药物表）。返回写入条数。"""
    from datetime import UTC, datetime

    cl = yaml.safe_load((SAFETY / "rules_classical.yaml").read_text(encoding="utf-8"))
    rg = yaml.safe_load((SAFETY / "rules_regulatory.yaml").read_text(encoding="utf-8"))
    now = datetime.now(UTC).isoformat(timespec="seconds")
    srcs = {**cl["sources"], **rg["sources"]}
    for sid, s in srcs.items():
        con.execute("INSERT OR IGNORE INTO source(source_id,title,source_type,identifier,license_id,created_at) "
                    "VALUES (?,?,?,?,?,?)", (f"safety:{sid}", s["title"],
                                             "classic" if s["license_id"] == "public-domain" and not s.get("url")
                                             else "guideline", s.get("url"), s["license_id"], now))

    def herb(name: str) -> str:
        hid = f"herb:{name}"
        con.execute("INSERT OR IGNORE INTO term(term_id,name_zh,name_zh_simp,category,source_id,license_id) "
                    "VALUES (?,?,?,?,?,?)", (hid, name, name, "herb", "safety:rumen_shiqin", "public-domain"))
        con.execute("INSERT OR IGNORE INTO herb(herb_id) VALUES (?)", (hid,))
        return hid

    rs = load_ruleset()
    n = 0
    with con:
        for i, r in enumerate(rs.pair):
            con.execute("INSERT OR IGNORE INTO herb_contraindication VALUES (?,?,?,?,NULL,NULL,?,?,?)",
                        (f"{r.rule_id}#{i}", r.rule_type, herb(r.herb_a), herb(r.herb_b), r.severity,
                         None, f"safety:{r.source_id}"))
            n += 1
        for r in rs.population:
            con.execute("INSERT OR IGNORE INTO herb_contraindication VALUES (?,?,?,NULL,NULL,?,?,?,?)",
                        (r.rule_id, "妊娠禁忌", herb(r.herb), "pregnancy", r.severity, None, f"safety:{r.source_id}"))
            n += 1
        for i, r in enumerate(rs.herb):
            rtype = "其他" if r.rule_type == "監管與品種" else "毒性剂量"
            con.execute("INSERT OR IGNORE INTO herb_contraindication VALUES (?,?,?,NULL,NULL,NULL,?,?,?)",
                        (f"{r.rule_id}#{i}", rtype, herb(r.herb), r.severity, r.finding, f"safety:{r.source_id}"))
            n += 1
    return n

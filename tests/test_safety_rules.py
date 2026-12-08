"""M6 安全规则库测试：十八反、十九畏、妊娠禁忌、监管与品种鉴别、本经下品。"""

import json
from pathlib import Path

from tcm_aire.common.contracts import ModuleResult, SafetyStatus
from tcm_aire.governance.registry import connect
from tcm_aire.knowledge.load_zhongjing import load_all
from tcm_aire.safety.rules import audit, default_engine, load_into_db, load_ruleset

ROOT = Path(__file__).resolve().parents[1]


def test_ruleset_loaded():
    rs = load_ruleset()
    assert len(rs.pair) >= 80 and len(rs.population) == 40 and len(rs.herb) >= 100
    assert {r.rule_type for r in rs.pair} == {"十八反", "十九畏"}


def test_eighteen_incompatible_blocks():
    assert audit(["甘草", "甘遂"])["status"] == "block"
    assert audit(["藜蘆", "白芍"])["status"] == "block"          # members：白芍属芍药
    assert audit(["川烏", "浙貝母"])["status"] == "block"


def test_nineteen_fear_warns_not_blocks():
    r = audit(["人參", "五靈脂"])
    assert r["status"] == "warn" and r["findings"][0]["type"] == "十九畏"


def test_pregnancy():
    assert audit(["水蛭"], ["pregnancy"])["status"] == "block"
    assert audit(["乾薑"], ["pregnancy"])["status"] == "warn"    # 仲景用于妊娠病，仅慎用
    assert audit(["乾薑"])["status"] == "pass"                   # 非孕期不提示


def test_regulatory_and_species():
    assert audit(["關木通"])["status"] == "block"
    r = audit(["防巳"])                                            # 底本讹字经规范化后命中
    assert r["status"] == "warn" and any(d["rule_id"] == "REG-ID-01" for d in r["findings"])


def test_known_zhongjing_conflicts_exactly():
    rep = json.loads((ROOT / "reports/zhongjing/formula_safety_audit.json").read_text(encoding="utf-8"))
    assert rep["summary"]["with_eighteen_incompatible"] == ["括蔞瞿麥丸", "甘遂半夏湯", "赤丸", "附子粳米湯"]
    assert "風引湯" in rep["summary"]["with_nineteen_fear"]
    assert "不構成用藥建議" in rep["disclaimer"]


def test_engine_gate_uses_rules():
    eng = default_engine()
    res = eng.gate(ModuleResult("formula", "0", {"x": 1}), herbs=["甘草", "海藻"])
    assert res.safety.status is SafetyStatus.BLOCK and not res.releasable
    res = eng.gate(ModuleResult("syndrome", "0", {"x": 1}), symptoms=["譫語"])
    assert res.safety.status is SafetyStatus.EMERGENCY


def test_rules_into_db():
    con = connect(":memory:")
    load_all(con)
    n = load_into_db(con)
    assert n > 200
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    types = {r[0] for r in con.execute("SELECT DISTINCT rule_type FROM herb_contraindication")}
    assert {"十八反", "十九畏", "妊娠禁忌", "其他", "毒性剂量"} <= types

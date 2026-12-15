"""《伤寒论》解析器与 V1.1 数据集测试。"""

import json
from pathlib import Path

import pytest

from tcm_aire.governance.registry import connect
from tcm_aire.knowledge.classic_parser import (
    extract_pulses,
    match_lexicon,
    parse_clause,
    parse_herb_line,
)
from tcm_aire.knowledge.load_classics import load

DATA = Path(__file__).resolve().parents[1] / "data" / "classics" / "shanghanlun"


def herbs(line):
    return [(h.herb, h.amount_text, h.processing) for h in parse_herb_line(line)]


# ---------- 解析器 ----------

def test_herb_line_basic():
    assert herbs("桂枝三兩（去皮）　芍藥三兩　甘草二兩（炙）") == [
        ("桂枝", "三兩", "去皮"), ("芍藥", "三兩", ""), ("甘草", "二兩", "炙")]


def test_herb_line_ban_xia_not_split():
    assert herbs("半夏半升（洗）")[0] == ("半夏", "半升", "洗")


def test_herb_line_shared_dose_keeps_own_processing():
    out = herbs("柴胡半斤　黃芩　人參　甘草（炙）　生薑各三兩（切）")
    assert out[1] == ("黃芩", "各三兩", "")
    assert out[3] == ("甘草", "各三兩", "炙")
    assert out[4] == ("生薑", "各三兩", "切")


def test_herb_line_special_forms():
    assert herbs("石膏如雞子大（碎）")[0] == ("石膏", "如雞子大", "碎")
    assert herbs("附子大者一枚（炮）")[0] == ("附子", "大者一枚", "炮")
    assert herbs("五味子半升")[0] == ("五味子", "半升", "")
    assert herbs("太一禹餘糧一斤（碎）")[0] == ("太一禹餘糧", "一斤", "碎")


def test_dose_in_preparation_line():
    p = parse_clause("少陰病、四逆、四逆散主之。\n\n甘草（炙）　枳實　柴胡　芍藥\n\n右四味、各十分、搗篩。")
    assert all(h.amount_text == "各十分" for h in p.formulas[0].herbs)


def test_formula_name_inference_and_relations():
    p = parse_clause("太陽中風、鼻鳴乾嘔者、桂枝湯主之。方一。\n\n桂枝三兩　芍藥三兩\n\n右二味、以水七升。")
    assert p.formulas[0].name == "桂枝湯" and p.formulas[0].name_method == "inferred_last_mentioned"
    assert p.mentions[0].relation == "主之"


def test_negated_relation():
    p = parse_clause("若酒客病、不可與桂枝湯、得之則嘔。")
    assert p.mentions[0].name == "桂枝湯" and p.mentions[0].relation == "不可與"


def test_heading_blocks():
    text = "若少氣者、梔子甘草豉湯主之。\n\n梔子豉湯方\n\n梔子十四個　香豉四合\n\n右二味。\n\n梔子甘草豉湯方\n\n梔子十四個　甘草二兩\n\n右二味。"
    p = parse_clause(text)
    assert [b.name for b in p.formulas] == ["梔子豉湯", "梔子甘草豉湯"]


def test_known_names_trim_narrative():
    p = parse_clause("臥起不安者、桂枝去芍藥加蜀漆牡蠣龍骨救逆湯主之。",
                     frozenset({"桂枝去芍藥加蜀漆牡蠣龍骨救逆湯"}))
    assert p.mentions[0].name == "桂枝去芍藥加蜀漆牡蠣龍骨救逆湯"


def test_pulses_and_lexicon_negation():
    assert extract_pulses("脈浮緊、脈陰陽俱緊者") == ["浮", "緊"]
    assert extract_pulses("脈微細、但欲寐") == ["微", "細"]
    assert match_lexicon("發熱、不惡寒、無汗而喘", ["惡寒", "不惡寒", "發熱", "無汗", "汗出", "喘"]) == [
        "發熱", "不惡寒", "無汗", "喘"]


# ---------- 数据集 ----------

def rows(name):
    return [json.loads(x) for x in (DATA / name).read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.fixture(scope="module")
def clauses():
    return rows("clauses.jsonl")


@pytest.fixture(scope="module")
def formulas():
    return {f["name_trad"]: f for f in rows("formulas.jsonl")}


def test_398_clauses_complete(clauses):
    assert [c["clause_no"] for c in clauses] == list(range(1, 399))
    counts = {}
    for c in clauses:
        counts[c["channel"]] = counts.get(c["channel"], 0) + 1
    assert counts == {"太陽": 178, "陽明": 84, "少陽": 10, "太陰": 8, "少陰": 45, "厥陰": 56,
                      "霍亂": 10, "陰陽易差後勞復": 7}


def test_every_record_has_provenance(clauses, formulas):
    for r in [*clauses, *formulas.values()]:
        assert r["source_id"] and r["license_id"] == "CC-BY-SA-4.0"
        assert r["needs_review"] if "needs_review" in r else r["extraction"]["needs_review"]


def test_checklist_fully_matched():
    m = json.loads((DATA / "MANIFEST.json").read_text(encoding="utf-8"))
    assert m["checklist"]["missing"] == [] and m["checklist"]["not_in_checklist"] == []
    assert m["counts"]["formulas"] == 113


@pytest.mark.parametrize("name,expected", [
    ("桂枝湯", ["桂枝三兩", "芍藥三兩", "甘草二兩", "生薑三兩", "大棗十二枚"]),
    ("麻黃湯", ["麻黃三兩", "桂枝二兩", "甘草一兩", "杏仁七十個"]),
    ("小柴胡湯", ["柴胡半斤", "黃芩各三兩", "人參各三兩", "甘草各三兩", "生薑各三兩", "大棗十二枚", "半夏半升"]),
    ("四逆湯", ["甘草二兩", "乾薑一兩半", "附子一枚"]),
])
def test_known_compositions(formulas, name, expected):
    assert [h["herb"] + (h["amount_text"] or "") for h in formulas[name]["herbs"]] == expected


def test_supplemented_formulas_are_flagged(formulas):
    for n in ("半夏瀉心湯", "吳茱萸湯"):
        assert formulas[n]["supplemented_from"]


def test_no_modern_gram_conversion(formulas):
    for f in formulas.values():
        for h in f["herbs"]:
            assert "g" not in (h["amount_text"] or "") and "克" not in (h["amount_text"] or "")


def test_load_into_sqlite():
    con = connect(":memory:")
    stats = load(con)
    assert stats["clauses"] == 398 and stats["formulas"] == 113
    row = con.execute(
        "SELECT relation FROM clause_formula WHERE clause_id='shanghanlun:song:017' AND formula_id='formula:桂枝湯'"
    ).fetchone()
    assert row == ("不可與",)
    assert con.execute("SELECT COUNT(*) FROM clause_finding WHERE needs_review=0").fetchone()[0] == 0


def test_tongue_findings_loaded():
    con = connect(":memory:")
    load(con)
    n = con.execute("SELECT COUNT(DISTINCT clause_id) FROM clause_finding WHERE finding_type='tongue'").fetchone()[0]
    assert n == 7   # 第 129、130、137、168、221、222、230 条


def test_data_files_use_lf_only():
    """哈希预登记依赖字节一致：数据与题库文件不得含 CR（见 .gitattributes）。"""
    root = DATA.parents[1]
    for p in [*root.rglob("*.jsonl"), *root.rglob("*.json"), *root.rglob("*.yaml")]:
        assert b"\r" not in p.read_bytes(), p

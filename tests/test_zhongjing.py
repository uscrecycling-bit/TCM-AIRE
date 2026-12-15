"""仲景全书（金匮要略）、神农本草经、难经 数据与入库测试。"""

import json
from pathlib import Path

import pytest

from tcm_aire.governance.registry import connect
from tcm_aire.knowledge.classic_parser import parse_clause
from tcm_aire.knowledge.load_zhongjing import alias_map, canonical, load_all

DATA = Path(__file__).resolve().parents[1] / "data" / "classics"


def rows(book, name):
    return [json.loads(x) for x in (DATA / book / name).read_text(encoding="utf-8").splitlines() if x.strip()]


# ---------- 解析器：金匮的标题写法 ----------

def test_annotated_headings():
    t = "虛勞裏急、小建中湯主之。\n\n千金翼炙甘草湯（一云復脈湯）　治虛勞不足、汗出而悶。\n\n甘草四兩（炙）　桂枝三兩\n\n右二味。"
    p = parse_clause(t, annotated_headings=True)
    assert p.formulas[0].name == "千金翼炙甘草湯" and p.formulas[0].indication.startswith("治虛勞")


def test_same_line_heading_keeps_processing():
    t = "宜鼈甲煎丸。\n\n鼈甲煎丸方　鼈甲十二分（炙）　烏扇三分（燒）\n\n右二味、為末。"
    b = parse_clause(t, annotated_headings=True).formulas[0]
    assert b.name == "鼈甲煎丸" and (b.herbs[0].herb, b.herbs[0].processing) == ("鼈甲", "炙")


def test_extension_a_characters_kept():
    t = "大黃䗪蟲丸主之。\n\n大黃十分　䗪蟲半升\n\n右二味。"
    p = parse_clause(t, annotated_headings=True)
    assert p.formulas[0].name == "大黃䗪蟲丸" and p.formulas[0].herbs[1].herb == "䗪蟲"


def test_bare_equal_parts():
    t = "蜀漆散方\n\n蜀漆　雲母　龍骨等分。\n\n右三味、杵為散。"
    hs = parse_clause(t, annotated_headings=True).formulas[0].herbs
    assert [h.amount_text for h in hs] == ["等分"] * 3


# ---------- 金匮要略 ----------

@pytest.fixture(scope="module")
def jk():
    return {f["name_trad"]: f for f in rows("jinkui", "formulas.jsonl")}


def test_jinkui_coverage():
    cl = rows("jinkui", "clauses.jsonl")
    assert len(cl) == 595 and len({c["chapter_no"] for c in cl}) == 25
    assert [c["clause_seq"] for c in cl] == list(range(1, 596))
    m = json.loads((DATA / "jinkui" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert m["counts"]["formulas"] >= 170 and len(m["counts"]["unresolved_formula_blocks"]) <= 15


@pytest.mark.parametrize("name,expected", [
    ("黃耆桂枝五物湯", ["黃耆三兩", "芍藥三兩", "桂枝三兩", "生薑六兩", "大棗十二枚"]),
    ("麥門冬湯", ["麥門冬七升", "半夏一升", "人參二兩", "甘草二兩", "粳米三合", "大棗十二枚"]),
    ("三物黃芩湯", ["黃芩一兩", "苦參二兩", "乾地黃四兩"]),
])
def test_jinkui_compositions(jk, name, expected):
    assert [h["herb"] + (h["amount_text"] or "") for h in jk[name]["herbs"]] == expected


def test_jinkui_faithful_missing_dose(jk):
    # 四部叢刊本腎氣丸“澤瀉”原文無劑量：保持空，不得補
    zx = next(h for h in jk["腎氣丸"]["herbs"] if h["herb"] == "澤瀉")
    assert zx["amount_text"] is None


def test_jinkui_fufang_attribution(jk):
    assert jk["炙甘草湯"]["attributed_source"] == "千金翼"
    assert jk["大黃䗪蟲丸"]["herbs"][-1]["herb"] == "䗪蟲"


# ---------- 神农本草经 ----------

def test_bencao():
    d = {x["name_trad"]: x for x in rows("bencao", "drugs.jsonl")}
    assert len(d) == 363
    assert sum(x["grade"] == "上品" for x in d.values()) == 147
    assert (d["甘草"]["grade"], d["甘草"]["tastes"], d["甘草"]["nature"]) == ("上品", ["甘"], "平")
    assert d["大黃"]["nature"] == "寒" and d["大黃"]["grade"] == "下品"
    assert set(d["人參"]["aliases"]) >= {"人銜", "鬼蓋"}
    assert all(x["nature"] in (None, "平", "寒", "溫", "微寒", "微溫", "大熱", "大寒", "熱", "涼") for x in d.values())


# ---------- 难经 ----------

def test_nanjing():
    n = rows("nanjing", "clauses.jsonl")
    assert [c["clause_no"] for c in n] == list(range(1, 82))
    assert "寸口" in n[0]["text_trad"]


# ---------- 授权与入库 ----------

def test_provenance_everywhere():
    for book, name in [("jinkui", "clauses.jsonl"), ("jinkui", "formulas.jsonl"), ("bencao", "drugs.jsonl"),
                       ("nanjing", "clauses.jsonl")]:
        for r in rows(book, name):
            assert r["source_id"] and r["license_id"] == "CC-BY-SA-4.0"


def test_alias_map():
    a = alias_map()
    assert canonical("黃茋", a) == "黃耆" and canonical("防巳", a) == "防己" and canonical("甘草如指大", a) == "甘草"
    assert a["桂枝"]["certainty"] == "uncertain"


def test_load_all():
    con = connect(":memory:")
    s = load_all(con)
    assert (s["clauses_shanghanlun"], s["clauses_jinkui"], s["clauses_nanjing"]) == (398, 595, 81)
    assert s["bencao_drugs"] == 363 and s["herbs_linked_to_bencao"] >= 120
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    # 规范化：底本“黃茋”入库为 herb:黃耆，并对照本经“黃耆”
    assert con.execute("SELECT canonical_id FROM herb_alias WHERE raw_name='黃茋'").fetchone() == ("herb:黃耆",)
    row = con.execute("SELECT b.name_trad, hb.certainty FROM herb_bencao hb JOIN bencao_drug b USING(bencao_id) "
                      "WHERE hb.herb_id='herb:茯苓'").fetchone()
    assert row == ("伏苓", "high")

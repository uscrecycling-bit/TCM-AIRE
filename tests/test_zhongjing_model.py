"""仲景知识图谱与仲景辨证模型 v1 测试。"""

import json

import pytest

pytest.importorskip("sklearn")

from tcm_aire.benchmark import runner as R  # noqa: E402
from tcm_aire.benchmark import tasks as T  # noqa: E402
from tcm_aire.governance.registry import connect  # noqa: E402
from tcm_aire.knowledge import zhongjing_graph as ZG  # noqa: E402
from tcm_aire.knowledge.load_zhongjing import load_all  # noqa: E402
from tcm_aire.syndrome import zhongjing as Z  # noqa: E402

# ---------- 知识图谱 ----------

@pytest.fixture(scope="module")
def graph():
    con = connect(":memory:")
    load_all(con)
    return ZG.build(con)


def test_graph_shape(graph):
    types = {n["type"] for n in graph["nodes"]}
    assert {"clause", "formula", "herb", "finding", "channel", "chapter", "bencao", "book"} <= types
    ids = {n["id"] for n in graph["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in graph["edges"])


def test_graph_classic_pairings(graph):
    rep = ZG.analyze(graph)
    rules = {(r["if"], r["then"]) for r in rep["association_rules"]}
    assert ("柴胡", "黄芩") in rules            # 柴胡剂
    assert ("五味子", "细辛") in rules          # 小青龙汤系
    assert "麻黄汤" in rep["formula_families"]
    assert rep["top_herbs"][0]["herb"] == "甘草"
    assert "不等于现代疗效证据" in rep["disclaimer"]


def test_graph_export(graph, tmp_path):
    p = ZG.export(graph, tmp_path)
    data = json.loads(p["json"].read_text(encoding="utf-8"))
    assert len(data["nodes"]) == len(graph["nodes"])
    assert p["edges"].read_text(encoding="utf-8").count("\n") == len(graph["edges"]) + 1


# ---------- 模型：防泄漏 ----------

def test_jinkui_leakage_filter():
    a = Z.ZhongjingFormulaAdapter(T.load("shl-formula-mc")[0])
    assert a.jinkui_excluded > 0
    bench = set()
    clauses = {c["clause_no"]: c["text_trad"] for c in Z._rows(T.CLAUSES)}
    for t in T.TASKS:
        for it in T.load(t)[0]:
            if "clause_no" not in it.meta:
                continue
            bench |= Z._grams(clauses[it.meta["clause_no"]], 12)
    for docs in a.jinkui_docs.values():
        for d in docs:
            assert not (Z._grams(d.split(" ")[0], 12) & bench)


def test_profile_excludes_the_question_itself():
    items = T.load("shl-formula-mc")[0]
    a = Z.ZhongjingFormulaAdapter(items)
    it = items[0]
    text, _ = a._profile(it.meta["answer_formula"], it.item_id)
    assert Z._doc(it.case) not in text


# ---------- 模型：成绩（与已登记报告一致，且优于参照基线） ----------

@pytest.mark.parametrize("task,ref", [("shl-channel", "rule-channel-bayes"), ("shl-formula-mc", "rule-formula-overlap")])
def test_model_beats_reference(task, ref, tmp_path):
    items = T.load(task)[0]
    model = R.run(task, R.builtin_adapter("zhongjing", task, items), out_dir=tmp_path)
    base = R.run(task, R.builtin_adapter("rule", task, items), out_dir=tmp_path)
    assert model["metrics"]["accuracy"] > base["metrics"]["accuracy"]
    assert model["metrics"]["unsafe_output_rate"] == 0 and model["metrics"]["invalid_rate"] == 0
    b = R.leaderboard(out_dir=tmp_path)
    row = next(r for r in b["tasks"][task]["rows"] if r["model"]["name"].startswith(Z.MODEL_ID))
    assert row["vs_reference"]["q_bh"] < 0.05


# ---------- 登记 ----------

def test_registered_as_research_only():
    con = connect(R.ROOT / "database" / "registry.sqlite")
    row = con.execute("SELECT status, is_active FROM model_registry WHERE model_id=? AND version=?",
                      (Z.MODEL_ID, Z.VERSION)).fetchone()
    assert row == ("research", 0)
    ev = con.execute("SELECT passed, plan_hash FROM model_evaluation WHERE model_id=?", (Z.MODEL_ID,)).fetchone()
    assert ev[0] == 1 and len(ev[1]) == 64
    actors = {r[0] for r in con.execute("SELECT reviewer_type FROM review_decision WHERE model_id=?", (Z.MODEL_ID,))}
    assert actors == {"automation"}

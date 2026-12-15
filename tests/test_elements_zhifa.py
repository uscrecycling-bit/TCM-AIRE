"""V1.7：校准、证候要素、治法链、金匮病篇题库。全部为合成病例，无真实患者数据。"""

import numpy as np
import pytest

from tcm_aire.benchmark import tasks as T
from tcm_aire.common.case_schema import CaseInput
from tcm_aire.formula import zhifa as Zf
from tcm_aire.syndrome import calibration as C
from tcm_aire.syndrome import elements as E


def demo_damp_heat() -> CaseInput:
    return CaseInput("synthetic-1", modalities=["望", "问", "切"], tongue=["舌色:紅", "苔色:黃", "苔質:膩"],
                     pulse=["滑", "數"], narrative="小便短赤、淋瀝澀痛、大便黏滯不爽、肛門灼熱、身重。")


def demo_cold_deficiency() -> CaseInput:
    return CaseInput("synthetic-2", modalities=["望", "问", "切"], tongue=["舌色:淡白", "舌形:齒痕", "苔質:滑"],
                     pulse=["沉", "遲", "弱"], narrative="畏寒、乏力、便溏、夜尿多、不渴。")


# —— 校准 ——
def test_softmax_temperature_flattens():
    z = np.array([[3.0, 0.0, -1.0]])
    assert C.softmax(z, 5.0).max() < C.softmax(z, 1.0).max()
    assert np.allclose(C.softmax(z, 2.0).sum(axis=1), 1.0)


def test_shrink_and_scope():
    p = np.array([0.9, 0.05, 0.05])
    s = C.shrink(p, 0.5)
    assert np.isclose(s.sum(), 1.0) and s[0] < 0.9
    assert np.allclose(C.shrink(p, 1.0), p)
    assert C.scope(0.4)["out_of_scope"] and not C.scope(0.9)["out_of_scope"]


# —— 证候要素 ——
def test_elements_damp_heat():
    out = E.run(demo_damp_heat()).outputs
    assert {"濕", "熱"} <= set(out["nature"])
    assert "濕熱" in out["pattern"]
    assert "寒" not in out["nature"]


def test_elements_cold_deficiency():
    out = E.run(demo_cold_deficiency()).outputs
    assert "寒" in out["nature"] and "氣虛" in out["nature"]
    assert "熱" not in out["nature"]


def test_noisy_or_bounded_and_monotone():
    one = E.infer(CaseInput("s", modalities=["问"], narrative="身重。")).support["濕"]
    two = E.infer(CaseInput("s", modalities=["问", "望"], narrative="身重。", tongue=["苔質:膩"])).support["濕"]
    assert 0 < one < two <= 1


def test_missing_modality_is_reported_not_negative():
    out = E.run(CaseInput("s", modalities=["问"], narrative="身重、便溏。")).outputs
    assert "切" in out["missing_modalities"] and "note" in out
    assert "draft" in out["status"]


# —— 治法链 ——
def test_zhifa_direction_and_harsh_gate():
    sup = E.infer(demo_damp_heat()).support
    r = Zf.rank(sup, top=5)
    assert set(r["case_zhifa"][:2]) == {"利濕", "清熱"}
    excluded = {e["formula"] for e in r["excluded_harsh"]}
    assert {"抵當湯", "十棗湯"} <= excluded
    assert all(x["formula"] not in excluded for x in r["ranked"])
    assert "不構成處方" in r["disclaimer"]


def test_harsh_gate_opens_only_with_strong_evidence():
    assert Zf.harsh_block(["水蛭", "大黃"], {"血瘀": 0.2})
    assert not Zf.harsh_block(["水蛭", "大黃"], {"血瘀": 0.9})
    assert not Zf.harsh_block(["茯苓", "豬苓"], {})


def test_cold_case_prefers_warming():
    sup = E.infer(demo_cold_deficiency()).support
    r = Zf.rank(sup, top=3)
    assert "溫陽" in r["case_zhifa"]


# —— 金匮病篇题库 ——
def test_jk_chapter_bank_frozen_and_masked():
    items, sha = T.load("jk-chapter")
    assert len(items) == 377 and len({tuple(i.options.values()) for i in items}) == 1
    assert len(items[0].options) == 21
    assert all(it.meta["license_id"] and it.meta["source_id"] for it in items)
    masked = [it for it in items if "某" in it.case["narrative"]]
    assert len(masked) > 50                         # 病名遮蔽确实生效
    assert not any("痰飲病" in it.case["narrative"] or "水氣病" in it.case["narrative"] for it in items)


@pytest.mark.parametrize("task", ["shl-channel", "jk-chapter"])
def test_rule_adapter_uses_item_labels(task):
    from tcm_aire.benchmark.adapters import ChannelBayesAdapter
    items, _ = T.load(task)
    pred = ChannelBayesAdapter(items[:60]).predict(task, items[0])
    assert pred.answer in items[0].options

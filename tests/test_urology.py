"""泌尿男科模块 v0.1：全部为合成病例，无真实患者数据。"""

from tcm_aire.common.case_schema import CaseInput
from tcm_aire.specialty import urology as U


def damp_heat_prostate() -> CaseInput:
    return CaseInput("synthetic-cp", modalities=["望", "问"], tongue=["舌色:紅", "苔色:黃", "苔質:膩"],
                     narrative="會陰脹痛，久坐加重，射精痛，精液黄，尿道灼热，尿后余沥。")


def kidney_yang() -> CaseInput:
    return CaseInput("synthetic-ky", modalities=["望", "问", "切"], tongue=["舌色:淡白", "苔質:滑"], pulse=["沉", "遲"],
                     narrative="畏寒肢冷，腰痠，夜尿多，尿后余沥，阳痿，性欲减退，不渴。")


def test_damp_heat_prostate():
    o = U.run(damp_heat_prostate()).outputs
    assert o["diseases"][0]["disease"] == "精濁"
    lead = [s["syndrome"] for s in o["syndromes"] if s["key_met"]][:3]
    assert "濕熱下注" in lead or "濕熱瘀滯" in lead
    assert {"清熱", "利濕"} <= set(o["zhifa"])
    assert any(f["formula"] == "豬苓湯" for f in o["reference_formulas"])
    assert any("第84條" in c for c in o["classical_cautions"])
    assert "不构成诊断或处方" in o["disclaimer"]


def test_kidney_yang_not_damp_heat():
    o = U.run(kidney_yang()).outputs
    assert o["syndromes"][0]["syndrome"] == "腎陽虛衰"
    assert "溫陽" in o["zhifa"]
    assert not any(s["syndrome"] == "濕熱下注" and s["key_met"] for s in o["syndromes"])


def test_red_flags():
    c = CaseInput("s", modalities=["问"], narrative="发热，恶寒，会阴胀痛，尿道灼热。")
    o = U.run(c).outputs
    assert o["urgent"] and o["red_flags"][0]["level"] == "urgent"
    c = CaseInput("s", modalities=["问"], narrative="眼睛痛，射精痛，精液发黄。")
    assert any("葡萄膜炎" in f["msg"] and f["level"] == "soon" for f in U.run(c).outputs["red_flags"])
    c = CaseInput("s", modalities=["问"], narrative="血精。")
    assert any("血精" in f["msg"] and f["level"] == "check" for f in U.run(c).outputs["red_flags"])
    assert U.run(damp_heat_prostate()).outputs["red_flags"] == []


def test_formula_references_exist_in_db():
    import json
    from pathlib import Path
    root = Path(U.__file__).resolve().parents[3]
    names = {json.loads(x)["name_trad"] for b in ("shanghanlun", "jinkui")
             for x in (root / f"data/classics/{b}/formulas.jsonl").read_text(encoding="utf-8").splitlines()}
    for f in U.knowledge()["formulas"]:
        assert (f["name"] in names) == f["in_db"], f["name"]


def test_missing_modalities_and_status():
    o = U.run(damp_heat_prostate()).outputs
    assert o["missing_modalities"] == ["闻", "切"]
    assert o["status"].startswith("draft")


def test_urgent_flags_and_abstain():
    o = U.run(CaseInput("s", modalities=["问"], narrative="睾丸坠胀，突发剧痛。")).outputs
    assert o["urgent"] and "睾丸扭转" in o["red_flags"][0]["msg"]
    o = U.run(CaseInput("s", modalities=["问"], narrative="眼痛，视物模糊。")).outputs
    assert o["urgent"]
    o = U.run(CaseInput("s", modalities=["问"], narrative="今天天氣不錯。")).outputs
    assert o["abstained"] and o["syndromes"] == [] and o["reference_formulas"] == []


def test_modern_differential_separate_and_cp_is_exclusion():
    o = U.run(damp_heat_prostate()).outputs
    assert "排除性诊断" in o["modern_differential"]["note"]
    assert "精濁" in [d["disease"] for d in o["diseases"]]


def test_shl_223_319_not_mixed():
    f = next(f for f in U.knowledge()["formulas"] if f["name"] == "豬苓湯")
    assert "223（" in f["src"] and "319（" in f["src"] and "不可混寫" in f["basis"]

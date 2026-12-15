"""泌尿男科模块 v0.2：全部为合成病例，无真实患者数据。"""

from dataclasses import asdict

import pytest

from tcm_aire.common.case_schema import CaseInput, Finding
from tcm_aire.common.contracts import ModuleRequest, SafetyStatus
from tcm_aire.specialty import urology as U
from tcm_aire.syndrome import elements as E


def damp_heat_prostate() -> CaseInput:
    return CaseInput("synthetic-cp", modalities=["望", "问"], tongue=["舌色:紅", "苔色:黃", "苔質:膩"],
                     narrative="會陰脹痛，久坐加重，射精痛，精液黄，尿道灼热，尿后余沥，小便短赤，小腹胀。")


def kidney_yang() -> CaseInput:
    return CaseInput("synthetic-ky", modalities=["望", "问", "切"], tongue=["舌色:淡白", "苔質:滑"], pulse=["沉", "遲"],
                     narrative="畏寒肢冷，腰痠，夜尿多，尿后余沥，阳痿，性欲减退，不渴。")


def _q(text: str) -> CaseInput:
    return CaseInput("s", modalities=["问"], narrative=text)


# —— 基本方向 ——
def test_damp_heat_prostate():
    r = U.run(damp_heat_prostate())
    o = r.outputs
    assert o["diseases"][0]["disease"] == "精濁"
    lead = [s["syndrome"] for s in o["syndromes"] if s["key_met"]][:3]
    assert "濕熱下注" in lead
    assert {"清熱", "利濕"} <= set(o["zhifa"])
    assert any(f["formula"] == "豬苓湯" for f in o["reference_formulas"])
    assert any("第84條" in c for c in o["classical_cautions"])
    assert "relative" not in o["syndromes"][0] and "不是概率" in o["score_note"]


def test_kidney_yang_not_damp_heat():
    o = U.run(kidney_yang()).outputs
    assert o["syndromes"][0]["syndrome"] == "腎陽虛衰"
    assert "溫陽" in o["zhifa"]
    assert not any(s["syndrome"] == "濕熱下注" and s["key_met"] for s in o["syndromes"])


# —— P0 安全门：急症只返回就医提示 ——
@pytest.mark.parametrize("text,key", [
    ("尿不出。", "急性尿潴留"),
    ("完全不能排尿", "急性尿潴留"),
    ("睾丸突发剧痛。", "睾丸扭转"),
    ("发热，恶寒，尿道灼热。", "急性前列腺炎"),
    ("眼睛痛，看东西模糊。", "眼科急诊"),
    ("眼红，怕光，射精痛。", "眼科急诊"),
])
def test_emergency_returns_only_referral(text, key):
    r = U.run(_q(text))
    assert r.safety.status is SafetyStatus.EMERGENCY
    assert set(r.outputs) == {"message", "red_flags", "safety_state"}
    assert any(key in m for m in r.outputs["red_flags"])
    assert not r.releasable


def test_negated_red_flags_do_not_fire():
    for text in ("没有发热，没有恶寒，尿道灼热。", "无尿不出。", "否认眼痛，射精痛。"):
        r = U.run(_q(text))
        assert r.safety.status is not SafetyStatus.EMERGENCY, text


def test_soon_and_check_levels_keep_research_output():
    o = U.run(_q("眼睛痛，射精痛，精液发黄。")).outputs
    assert any("葡萄膜炎" in f["msg"] and f["level"] == "soon" for f in o["red_flags"])
    assert "syndromes" in o
    o = U.run(_q("血精。")).outputs
    assert o["red_flags"][0]["level"] == "check"


def test_eye_redness_and_pain_split():
    lx = E.lexicon(U.EXTRA)
    assert lx.alias_to_term["眼红"] == "目赤" and lx.alias_to_term["眼痛"] == "目痛"
    assert lx.alias_to_term["睾丸痛"] == "睾丸痛" and lx.alias_to_term["睾丸坠胀"] == "睾丸墜脹"
    assert lx.alias_to_term["睾丸剧痛"] == "睾丸急痛"


# —— M6 集成 ——
def test_m6_checked_and_releasable():
    r = U.run(damp_heat_prostate())
    assert "unchecked" not in r.safety.findings and "m6:herb_rules_checked" in r.safety.findings
    assert r.safety.status in (SafetyStatus.PASS, SafetyStatus.WARN) and r.releasable


def test_mahuang_deprioritized_under_lin(monkeypatch):
    k = dict(U.knowledge())
    k["formulas"] = [*k["formulas"], {"name": "麻黃湯", "src": "測試", "syndromes": ["濕熱下注"], "basis": "測試",
                                      "in_db": True}]
    monkeypatch.setattr(U, "knowledge", lambda: k)
    rows, _, _ = U.reference_formulas(["濕熱下注"], ["精濁"])
    assert rows[-1]["formula"] == "麻黃湯" and rows[-1]["deprioritized"]
    rows, _, _ = U.reference_formulas(["濕熱下注"], [])            # 非淋浊病例不降权
    assert not next(r for r in rows if r["formula"] == "麻黃湯")["deprioritized"]


def test_later_formulas_marked_unverified():
    o = U.run(damp_heat_prostate()).outputs
    later = [f for f in o["reference_formulas"] if not f["in_database"]]
    assert later and all(not f["verified_composition"] and "未入庫" in f["note"] for f in later)


# —— P1 证据处理 ——
def test_structured_negation_not_reintroduced_by_narrative():
    c = CaseInput("s", modalities=["问"], inquiry=[Finding(term="射精痛", negated=True)], narrative="射精痛。")
    assert "射精痛" not in E.infer(c, U.EXTRA).recognized


def test_duplicate_tongue_codes_counted_once():
    one = E.infer(CaseInput("s", modalities=["望"], tongue=["苔質:膩"])).support["濕"]
    two = E.infer(CaseInput("s", modalities=["望"], tongue=["苔質:膩", "苔質:膩"])).support["濕"]
    assert one == two


def test_key_elements_counterexamples():
    sy = {r["syndrome"]: r for r in U.syndromes({"濕": 0.9, "熱": 0.9})}          # 无下焦
    assert not sy["濕熱下注"]["key_met"] and "下焦" in sy["濕熱下注"]["lacking"]
    sy = {r["syndrome"]: r for r in U.syndromes({"脾": 0.9, "濕": 0.9})}          # 无气虚
    assert not sy["脾虛濕盛"]["key_met"]
    sy = {r["syndrome"]: r for r in U.syndromes({"血瘀": 0.9})}                  # 无气滞
    assert not sy["氣滯血瘀"]["key_met"]
    sy = {r["syndrome"]: r for r in U.syndromes({"肝膽": 0.9, "熱": 0.9})}        # 无湿
    assert not sy["肝膽濕熱"]["key_met"]


def test_abstain_and_uncertainty_bounds():
    r = U.run(CaseInput("s", modalities=[], narrative="今天天氣不錯。"))
    assert r.outputs["abstained"] and r.outputs["syndromes"] == [] and r.outputs["reference_formulas"] == []
    assert 0.0 <= r.uncertainty <= 1.0


# —— 词表隔离与契约 ——
def test_general_lexicon_unaffected_by_specialty():
    assert "滴白" not in E.lexicon().alias_to_term and "滴白" in E.lexicon(U.EXTRA).alias_to_term


def test_alias_collisions_are_declared():
    import yaml
    declared = set(yaml.safe_load(E.URO_LEXICON.read_text(encoding="utf-8"))["intended_overrides"])
    assert set(E.alias_collisions(U.EXTRA)) == declared


def test_module_request_contract():
    req = ModuleRequest(module=U.MODULE, inputs={"case": asdict(damp_heat_prostate())})
    assert U.handle(req).module == U.MODULE
    with pytest.raises(ValueError):
        U.handle(ModuleRequest(module="other", inputs={}))


def test_formula_references_exist_and_sourced():
    import json
    from pathlib import Path
    root = Path(U.__file__).resolve().parents[3]
    names = {json.loads(x)["name_trad"] for b in ("shanghanlun", "jinkui")
             for x in (root / f"data/classics/{b}/formulas.jsonl").read_text(encoding="utf-8").splitlines()}
    for f in U.knowledge()["formulas"]:
        assert (f["name"] in names) == f["in_db"], f["name"]
    ledger = (root / "data" / "LEDGER.yaml").read_text(encoding="utf-8")
    for key in ("shanghanlun", "jinkui"):
        assert U.knowledge()["sources"][key]["source_id"] in ledger


def test_shl_223_319_not_mixed():
    f = next(f for f in U.knowledge()["formulas"] if f["name"] == "豬苓湯")
    assert "223（" in f["src"] and "319（" in f["src"] and "不可混寫" in f["basis"]

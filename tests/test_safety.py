"""医疗安全模块与隐私扫描测试。示例规则仅用于测试接口，正式规则须带出处入库。"""

from tcm_aire.common.contracts import ModuleRequest, ModuleResult, SafetyStatus
from tcm_aire.privacy.phi_scanner import scan_text
from tcm_aire.safety.engine import EMERGENCY_MESSAGE, PairRule, PopulationRule, SafetyEngine
from tcm_aire.syndrome import engine as syndrome

ENGINE = SafetyEngine(
    pair_rules=[PairRule("R1", "十八反", "甘草", "甘遂", "contraindicated", "test-source")],
    population_rules=[PopulationRule("P1", "附子", "pregnancy", "avoid", "test-source")],
    red_flags={"胸痛", "意识障碍"},
)


def _result():
    return ModuleResult("syndrome", "0", {"top": "x"})


def test_unchecked_result_not_releasable():
    assert not _result().releasable


def test_red_flag_overrides_everything():
    r = ENGINE.gate(_result(), symptoms=["胸痛", "发热"])
    assert r.safety.status is SafetyStatus.EMERGENCY
    assert r.outputs == {"message": EMERGENCY_MESSAGE}
    assert not r.releasable


def test_contraindicated_pair_blocks():
    r = ENGINE.gate(_result(), herbs=["甘草", "甘遂"])
    assert r.safety.status is SafetyStatus.BLOCK and not r.releasable


def test_population_rule_blocks():
    r = ENGINE.gate(_result(), herbs=["附子"], populations=["pregnancy"])
    assert r.safety.status is SafetyStatus.BLOCK


def test_clean_passes():
    r = ENGINE.gate(_result(), symptoms=["发热"], herbs=["甘草"])
    assert r.safety.status is SafetyStatus.PASS and r.releasable


def test_syndrome_baseline_explainable():
    kb = syndrome.SyndromeKnowledge(
        weights={"风寒表证": {"恶寒": 1.0, "发热": 0.6, "无汗": 0.8}, "风热表证": {"发热": 1.0, "咽痛": 0.9, "恶寒": 0.2}},
        primary={"风寒表证": frozenset({"恶寒"}), "风热表证": frozenset({"咽痛"})},
    )
    res = syndrome.run(ModuleRequest("syndrome", {"symptoms": {"恶寒": 3, "无汗": 2, "发热": 1}}), kb)
    assert res.outputs["top"] == "风寒表证"
    assert res.evidence and res.uncertainty is not None
    assert "研究用途" in res.disclaimer
    assert not res.releasable  # 未经 M6 过滤


def test_phi_scanner_detects():
    fake = "患者姓名: 张三\n电话 13800000000\n身份证 110101199003071234"  # phi-scan: allow
    hits = scan_text(fake)
    kinds = {h[1] for h in hits}
    assert {"patient_name_field", "cn_mobile", "cn_id_card"} <= kinds
    assert scan_text("舌淡红，苔薄白，脉浮紧") == []


def test_phi_scanner_ignores_hashes():
    assert scan_text("commit c0c971c50fe16271a28f65bd19658936627d6de1") == []

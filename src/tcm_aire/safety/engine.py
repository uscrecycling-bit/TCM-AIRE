"""M6 现代医学与医疗安全模型。

V1.0：规则引擎骨架。规则数据来自 herb_contraindication 表与红旗症状表；
此处内置的示例规则仅用于测试接口，正式规则须带出处入库。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..common.contracts import ModuleResult, SafetyReport, SafetyStatus

VERSION = "0.1.0"

EMERGENCY_MESSAGE = "检测到可能的急症征象，请立即就医或拨打当地急救电话。本系统不提供进一步分析。"


@dataclass(frozen=True)
class PairRule:
    rule_id: str
    rule_type: str
    herb_a: str
    herb_b: str
    severity: str  # caution | avoid | contraindicated
    source_id: str


@dataclass(frozen=True)
class PopulationRule:
    rule_id: str
    herb: str
    population: str  # 如 'pregnancy'
    severity: str
    source_id: str


@dataclass(frozen=True)
class HerbRule:
    """单味药规则：监管禁用、品种鉴别、毒性提示。"""

    rule_id: str
    rule_type: str
    herb: str
    severity: str  # caution | avoid | contraindicated
    finding: str
    source_id: str


class SafetyEngine:
    def __init__(
        self,
        pair_rules: Iterable[PairRule] = (),
        population_rules: Iterable[PopulationRule] = (),
        red_flags: Iterable[str] = (),
        herb_rules: Iterable[HerbRule] = (),
    ) -> None:
        self.pair_rules = list(pair_rules)
        self.population_rules = list(population_rules)
        self.red_flags = set(red_flags)
        self.herb_rules = list(herb_rules)

    def check_symptoms(self, symptoms: Iterable[str]) -> SafetyReport:
        flagged = sorted(self.red_flags & set(symptoms))
        if flagged:
            return SafetyReport(SafetyStatus.EMERGENCY, tuple(f"red_flag:{s}" for s in flagged))
        return SafetyReport(SafetyStatus.PASS)

    def check_herbs(self, herbs: Iterable[str], populations: Iterable[str] = ()) -> SafetyReport:
        hs, pops = set(herbs), set(populations)
        findings, worst = [], SafetyStatus.PASS
        for r in self.pair_rules:
            if r.herb_a in hs and r.herb_b in hs:
                findings.append(f"{r.rule_type}:{r.rule_id}")
                worst = SafetyStatus.BLOCK if r.severity == "contraindicated" else max(worst, SafetyStatus.WARN, key=_rank)
        for r in self.population_rules:
            if r.herb in hs and r.population in pops:
                findings.append(f"{r.population}:{r.rule_id}")
                worst = SafetyStatus.BLOCK if r.severity in ("contraindicated", "avoid") else max(worst, SafetyStatus.WARN, key=_rank)
        for r in self.herb_rules:
            if r.herb in hs:
                findings.append(f"{r.rule_type}:{r.rule_id}")
                worst = (SafetyStatus.BLOCK if r.severity in ("contraindicated", "avoid")
                         else max(worst, SafetyStatus.WARN, key=_rank))
        return SafetyReport(worst, tuple(dict.fromkeys(findings)))

    def gate(self, result: ModuleResult, symptoms: Iterable[str] = (), herbs: Iterable[str] = (),
             populations: Iterable[str] = ()) -> ModuleResult:
        """所有 L3 输出的必经安全过滤。急症 → 清空输出；禁忌 → 阻断。"""
        sym = self.check_symptoms(symptoms)
        if sym.status is SafetyStatus.EMERGENCY:
            result.outputs = {"message": EMERGENCY_MESSAGE}
            result.safety = sym
            return result
        herb = self.check_herbs(herbs, populations)
        result.safety = herb
        if herb.status is SafetyStatus.BLOCK:
            result.outputs = {"message": "输出因安全规则被阻断。"}
        return result


def _rank(s: SafetyStatus) -> int:
    return {SafetyStatus.PASS: 0, SafetyStatus.WARN: 1, SafetyStatus.BLOCK: 2, SafetyStatus.EMERGENCY: 3}[s]

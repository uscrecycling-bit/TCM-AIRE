"""统一模块契约：所有 L3 模块只通过这些数据结构通信。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

DISCLAIMER = "研究用途，不构成诊疗建议。Research use only; not medical advice."


class SafetyStatus(str, Enum):
    PASS = "pass"
    WARN = "warn"
    BLOCK = "block"          # 输出被阻断
    EMERGENCY = "emergency"  # 红旗症状：仅提示立即就医


@dataclass(frozen=True)
class Evidence:
    """证据链条目：每个结论都必须能追溯到出处或规则。"""

    kind: str                 # 'source' | 'rule' | 'statistic' | 'model'
    ref: str                  # source_id / rule_id / 指标名
    contribution: float = 0.0
    note: str = ""


@dataclass(frozen=True)
class SafetyReport:
    status: SafetyStatus
    findings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModuleRequest:
    module: str
    inputs: dict[str, Any]
    request_id: str = ""


@dataclass
class ModuleResult:
    module: str
    version: str
    outputs: dict[str, Any]
    evidence: list[Evidence] = field(default_factory=list)
    uncertainty: float | None = None
    safety: SafetyReport = field(default_factory=lambda: SafetyReport(SafetyStatus.WARN, ("unchecked",)))
    disclaimer: str = DISCLAIMER

    @property
    def releasable(self) -> bool:
        """只有经过 M6 安全检查且未被阻断的结果才可展示。"""
        return self.safety.status in (SafetyStatus.PASS, SafetyStatus.WARN) and "unchecked" not in self.safety.findings

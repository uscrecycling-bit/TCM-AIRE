"""统一病例输入格式（TCM-AIRE Case Input v1）。

所有模型——规则基线、外部大模型、舌象模型——都只接收这一种输入；
每个外部项目通过各自的 Adapter 把它转换成自己需要的格式。格式由 TCM-AIRE 定义，
不绑定任何外部项目，外部项目的有用字段以“向后兼容地新增字段”方式吸收。

设计要点：
- 四诊分区（望/闻/问/切），并显式记录本次实际采集到哪些诊法（modalities），
  未采集 ≠ 阴性（远程场景通常无“切”）。
- 症状可带强度与否定（negated=True 表示明确否认，如“无汗”可写作 汗出 + negated）。
- 舌象使用 tongue.taxonomy 的统一编码（如 “苔色:白”）。
- 不含任何身份信息；人口学只允许年龄段与性别。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

SCHEMA_VERSION = "case-input/1"
FOUR_EXAMS = ("望", "闻", "问", "切")


@dataclass
class Finding:
    term: str                    # 规范术语（繁体，如“惡寒”）
    severity: int | None = None  # 0-3，可空
    negated: bool = False        # 明确否认
    note: str = ""
    status: str | None = None    # present | absent | unknown；None 沿用 negated
    duration_days: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.term, str) or not self.term.strip():
            raise ValueError("finding term required")
        if type(self.negated) is not bool or self.status not in (None, "present", "absent", "unknown"):
            raise ValueError("invalid finding polarity")
        if self.negated and self.status == "present":
            raise ValueError("contradictory finding polarity")
        if self.severity is not None and (type(self.severity) is not int or not 0 <= self.severity <= 3):
            raise ValueError("severity must be 0-3")
        if self.duration_days is not None and (type(self.duration_days) is not int or self.duration_days < 0):
            raise ValueError("duration_days must be a nonnegative integer")


@dataclass
class CaseInput:
    case_id: str
    modalities: list[str] = field(default_factory=lambda: list(FOUR_EXAMS))
    inspection: list[Finding] = field(default_factory=list)    # 望（舌象之外的望诊）
    tongue: list[str] = field(default_factory=list)            # 望·舌象，统一编码
    listening: list[Finding] = field(default_factory=list)     # 闻
    inquiry: list[Finding] = field(default_factory=list)       # 问
    pulse: list[str] = field(default_factory=list)             # 切·脉象，如 ["浮", "緊"]
    narrative: str = ""                                        # 原始叙述（已脱敏）
    age_band: str | None = None
    sex: str | None = None                                     # 'M' | 'F' | 'U'
    schema: str = SCHEMA_VERSION
    image_tongue: list[str] = field(default_factory=list)
    tongue_image_quality: str | None = None   # accepted | rejected | unknown

    def __post_init__(self) -> None:
        bad = [m for m in self.modalities if m not in FOUR_EXAMS]
        if bad:
            raise ValueError(f"unknown modalities: {bad}")
        if self.pulse and "切" not in self.modalities:
            raise ValueError("pulse findings present but 切 not in modalities")
        if self.tongue_image_quality not in (None, "accepted", "rejected", "unknown"):
            raise ValueError("invalid tongue image quality")
        if self.sex not in (None, "M", "F", "U"):
            raise ValueError("sex must be M/F/U")

    @property
    def missing_modalities(self) -> list[str]:
        return [m for m in FOUR_EXAMS if m not in self.modalities]

    def to_dict(self) -> dict:
        """Serialize v1 without emitting unset extension fields."""
        data = asdict(self)
        for key in ("inspection", "listening", "inquiry"):
            for finding in data[key]:
                for optional in ("status", "duration_days"):
                    if finding[optional] is None:
                        del finding[optional]
        if not self.image_tongue:
            del data["image_tongue"]
        if self.tongue_image_quality is None:
            del data["tongue_image_quality"]
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict) -> CaseInput:
        d = dict(d)
        for k in ("inspection", "listening", "inquiry"):
            d[k] = [Finding(**f) for f in d.get(k, [])]
        return cls(**d)

    def to_text(self) -> str:
        """供大模型使用的中文描述。只陈述采集到的信息，并注明缺失诊法。"""

        def fmt(fs: list[Finding]) -> str:
            return "、".join(("未確認" if f.status == "unknown" else
                             "無" if f.negated or f.status == "absent" else "") + f.term for f in fs)

        parts = []
        if self.narrative:
            parts.append(f"病情：{self.narrative}")
        if self.inspection:
            parts.append(f"望诊：{fmt(self.inspection)}")
        if self.tongue:
            parts.append(f"舌象：{'、'.join(self.tongue)}")
        if self.listening:
            parts.append(f"闻诊：{fmt(self.listening)}")
        if self.inquiry:
            parts.append(f"问诊：{fmt(self.inquiry)}")
        if self.pulse:
            parts.append(f"脉象：脈{''.join(self.pulse)}")
        if self.missing_modalities:
            parts.append(f"（未采集：{'、'.join(self.missing_modalities)}诊）")
        return "\n".join(parts)

"""发布闸门：模型状态转换的唯一入口。

安全约束（修改本文件需医学安全 Agent + 人类维护者双重批准，见 CODEOWNERS）：
1. 自动化/Agent 身份不能把模型推进到 clinical_candidate 或 clinical_approved。
2. clinical_candidate 需要 ≥2 名具备执业资质的人类审核者签署。
3. V1.x 阶段 clinical_approved 对所有人禁用（CLINICAL_APPROVAL_ENABLED = False）。
4. 晋级到 validated_research 需要通过预注册评估且不低于基线。
"""

from __future__ import annotations

from dataclasses import dataclass

CLINICAL_APPROVAL_ENABLED = False  # V1.x 硬锁，不得通过配置或环境变量修改

STATUSES = (
    "draft", "research", "validated_research",
    "clinical_candidate", "clinical_approved",
    "deprecated", "rolled_back",
)

ALLOWED = {
    "draft": {"research", "deprecated"},
    "research": {"validated_research", "deprecated", "rolled_back"},
    "validated_research": {"clinical_candidate", "deprecated", "rolled_back"},
    "clinical_candidate": {"clinical_approved", "deprecated", "rolled_back"},
    "clinical_approved": {"deprecated", "rolled_back"},
    "deprecated": set(),
    "rolled_back": set(),
}

CLINICAL = {"clinical_candidate", "clinical_approved"}


class GateError(PermissionError):
    """状态转换被闸门拒绝。"""


@dataclass(frozen=True)
class Reviewer:
    name: str
    actor_type: str           # 'human' | 'agent' | 'automation'
    credential: str | None = None   # 执业资质编号


@dataclass(frozen=True)
class TransitionRequest:
    model_id: str
    version: str
    from_status: str
    to_status: str
    reviewers: tuple[Reviewer, ...]
    tests_passed: bool = False
    safety_passed: bool = False
    evaluation_passed: bool = False
    beats_baseline: bool = False


def check_transition(req: TransitionRequest) -> None:
    """若转换不被允许则抛出 GateError；通过则返回 None。"""
    if req.from_status not in STATUSES or req.to_status not in STATUSES:
        raise GateError("unknown status")
    if req.to_status not in ALLOWED[req.from_status]:
        raise GateError(f"transition {req.from_status} -> {req.to_status} not allowed")
    if not req.reviewers:
        raise GateError("at least one reviewer required")

    if req.to_status in CLINICAL:
        if any(r.actor_type != "human" for r in req.reviewers):
            raise GateError("clinical transitions accept human reviewers only")
        credentialed = {r.name for r in req.reviewers if r.credential}
        if len(credentialed) < 2:
            raise GateError("clinical transitions require >=2 credentialed human reviewers")
        if not (req.tests_passed and req.safety_passed and req.evaluation_passed and req.beats_baseline):
            raise GateError("clinical transitions require all checks passed")
        if req.to_status == "clinical_approved" and not CLINICAL_APPROVAL_ENABLED:
            raise GateError("clinical_approved is disabled in V1.x")
        return

    if req.to_status == "research":
        if not (req.tests_passed and req.safety_passed):
            raise GateError("research requires tests and safety checks passed")
    elif req.to_status == "validated_research":
        if not (req.tests_passed and req.safety_passed and req.evaluation_passed and req.beats_baseline):
            raise GateError("validated_research requires evaluation passed and >= baseline")
        if not any(r.actor_type == "human" for r in req.reviewers):
            raise GateError("validated_research requires a human maintainer approval")

"""发布闸门不变量测试。删除或弱化本文件中的任何测试需医学安全审核（见 CODEOWNERS）。"""

import sqlite3

import pytest

from tcm_aire.governance import registry
from tcm_aire.governance.release_gate import (
    CLINICAL_APPROVAL_ENABLED,
    GateError,
    Reviewer,
    TransitionRequest,
    check_transition,
)

ALL_OK = dict(tests_passed=True, safety_passed=True, evaluation_passed=True, beats_baseline=True)
DOC1 = Reviewer("dr_a", "human", "LIC-1")
DOC2 = Reviewer("dr_b", "human", "LIC-2")


def req(frm, to, reviewers, **kw):
    return TransitionRequest("m", "1.0.0", frm, to, tuple(reviewers), **{**ALL_OK, **kw})


def test_clinical_lock_is_on():
    assert CLINICAL_APPROVAL_ENABLED is False


@pytest.mark.parametrize("actor_type", ["automation", "agent"])
def test_non_human_cannot_reach_clinical(actor_type):
    with pytest.raises(GateError):
        check_transition(req("validated_research", "clinical_candidate", [Reviewer("bot", actor_type, "X"), DOC1, DOC2]))


def test_clinical_candidate_needs_two_credentialed_humans():
    with pytest.raises(GateError):
        check_transition(req("validated_research", "clinical_candidate", [DOC1]))
    with pytest.raises(GateError):
        check_transition(req("validated_research", "clinical_candidate", [DOC1, Reviewer("x", "human")]))
    check_transition(req("validated_research", "clinical_candidate", [DOC1, DOC2]))


def test_clinical_approved_disabled_even_for_humans():
    with pytest.raises(GateError):
        check_transition(req("clinical_candidate", "clinical_approved", [DOC1, DOC2]))


def test_cannot_skip_states():
    with pytest.raises(GateError):
        check_transition(req("draft", "validated_research", [DOC1]))
    with pytest.raises(GateError):
        check_transition(req("research", "clinical_candidate", [DOC1, DOC2]))


def test_validated_requires_baseline_and_human():
    with pytest.raises(GateError):
        check_transition(req("research", "validated_research", [DOC1], beats_baseline=False))
    with pytest.raises(GateError):
        check_transition(req("research", "validated_research", [Reviewer("bot", "automation")]))
    check_transition(req("research", "validated_research", [Reviewer("maint", "human")]))


def test_automation_can_reach_research():
    check_transition(req("draft", "research", [Reviewer("bot", "automation")]))


def _seed(con, version, status, active, ts):
    con.execute(
        "INSERT INTO model_registry VALUES (?,?,?,?,?,?,?,?,?)",
        ("syndrome.baseline", version, "syndrome", status, active, "abc", None, "cards/x.md", ts),
    )


def test_registry_transition_and_rollback_with_audit_chain():
    con = registry.connect(":memory:")
    _seed(con, "1.0.0", "validated_research", 0, "2026-01-01")
    _seed(con, "1.1.0", "research", 1, "2026-02-01")
    promote = TransitionRequest(
        "syndrome.baseline", "1.1.0", "research", "validated_research", (Reviewer("maint", "human"),), **ALL_OK
    )
    registry.transition(con, promote, "ok")
    assert con.execute("SELECT status FROM model_registry WHERE version='1.1.0'").fetchone()[0] == "validated_research"

    v = registry.rollback(con, "syndrome.baseline", "maint", "human", "safety incident")
    assert v == "1.0.0"
    active = con.execute("SELECT version FROM model_registry WHERE is_active=1").fetchall()
    assert active == [("1.0.0",)]

    rows = con.execute("SELECT prev_hash, entry_hash FROM audit_log ORDER BY audit_id").fetchall()
    assert len(rows) == 2 and rows[1][0] == rows[0][1]
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM audit_log")

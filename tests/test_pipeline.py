import hashlib
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

from tcm_aire.common.contracts import ModuleRequest
from tcm_aire.evolution.engine import propose
from tcm_aire.formula import engine as formula
from tcm_aire.pathogenesis import engine as patho
from tcm_aire.research.tasks import run_cadence
from tcm_aire.validation.engine import AnalysisPlan, evaluate

ROOT = Path(__file__).resolve().parents[1]


def test_pathogenesis_runs():
    P = {"太阳": {"太阳": 0.6, "阳明": 0.3, "少阳": 0.1}, "阳明": {"阳明": 1.0}, "少阳": {"少阳": 0.7, "阳明": 0.3}}
    r = patho.run(ModuleRequest("pathogenesis", {"state": {"太阳": 1.0}, "steps": 2}), P)
    assert abs(sum(r.outputs["trajectory"][-1].values()) - 1) < 1e-9


def test_formula_runs():
    r = formula.run(ModuleRequest("formula", {"formulas": {"麻黄汤": ["麻黄", "桂枝", "杏仁", "甘草"],
                                                           "桂枝汤": ["桂枝", "芍药", "甘草", "生姜", "大枣"]}}))
    assert r.outputs["n_formulas"] == 2


def test_validation_requires_min_n_and_baseline():
    plan = AnalysisPlan("accuracy", 0.6, True, min_n=10)
    assert not evaluate(plan, [0.9] * 5, [1] * 5, [0.5] * 5)["passed"]
    rep = evaluate(plan, [0.9] * 10, [1] * 10, [0.4] * 10)
    assert rep["passed"] and rep["beats_baseline"]


def test_evolution_only_proposes():
    p = propose("syndrome.baseline", {"acc": 0.7}, {"acc": 0.8}, {"acc": True})
    assert p.status == "proposed" and not p.recommended


def test_daily_cadence(tmp_path):
    rep = run_cadence("daily", tmp_path)
    assert rep["ok"]
    assert list((tmp_path / "daily").glob("*.json"))
    snapshot = tmp_path / "daily" / "knowledge.sqlite"
    knowledge = next(result for result in rep["results"] if result["task"] == "knowledge_consistency")
    assert knowledge["sha256"] == hashlib.sha256(snapshot.read_bytes()).hexdigest()
    with closing(sqlite3.connect(snapshot)) as con:
        assert con.execute("SELECT COUNT(*) FROM classic_clause").fetchone() == (398,)
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_daily_cadence_preserves_snapshot_on_manifest_failure(tmp_path, monkeypatch):
    from tcm_aire.knowledge import load_classics

    assert run_cadence("daily", tmp_path)["ok"]
    snapshot = tmp_path / "daily" / "knowledge.sqlite"
    original = snapshot.read_bytes()
    source = tmp_path / "source"
    source.mkdir()
    (source / "MANIFEST.json").write_bytes((load_classics.DATA / "MANIFEST.json").read_bytes())
    (source / "clauses.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(load_classics, "DATA", source)

    report = run_cadence("daily", tmp_path)
    assert not report["ok"]
    assert snapshot.read_bytes() == original


def test_guard_scripts_pass():
    for s in ("check_workflows.py", "check_licenses.py"):
        assert subprocess.run([sys.executable, str(ROOT / "scripts" / s)]).returncode == 0


def test_dashboard_builds():
    assert subprocess.run([sys.executable, str(ROOT / "scripts" / "build_dashboard.py")]).returncode == 0
    assert "TCM-AIRE" in (ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")

import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from tcm_aire.common.case_schema import CaseInput
from tcm_aire.evolution.engine import EvaluationEvidence, propose
from tcm_aire.research import experiment, inference, tasks
from tcm_aire.safety.engine import SafetyEngine


def case(terms=None, **fields):
    return {"provenance": inference.SYNTHETIC, "red_flag_screened": True,
            "case": {"case_id": "synthetic-input", "modalities": ["问"],
                     "inquiry": terms or [], **fields}}


def test_missing_contradiction_and_deduplication():
    fatigue = {"term": "乏力"}
    base = inference.infer(case([fatigue]))["outputs"]
    mixed = inference.infer(case([fatigue, {"term": "疲倦"}, {"term": "没有发热"},
                                 {"term": "盗汗", "status": "unknown"}, {"term": "测试未匹配项"}],
                                inspection=[{"term": "口苦"}]))["outputs"]
    assert mixed["support"] == base["support"]
    assert {e["term"] for e in mixed["counterevidence"]} == {"發熱"}
    assert mixed["coverage"]["missing"] == ["望", "闻", "切"]
    assert mixed["coverage"]["unknown"] == 1
    assert mixed["unmatched"] == [{"field": "问", "index": 4}]
    assert mixed["ignored"][0]["reason"] == "modality_not_collected"
    conflict = inference.infer(case([fatigue, {"term": "疲倦", "negated": True}]))
    assert conflict["safety"]["status"] == "block"
    assert conflict["outputs"]["support"] == conflict["outputs"]["counterevidence"] == []
    assert conflict["outputs"]["conflicts"][0]["term"] == "乏力"


def test_image_quality_and_nonindependent_tongue_observations():
    observation = case([{"term": "乏力"}], modalities=["望", "问"], tongue=["苔色:白"],
                       image_tongue=["苔色:黃"], tongue_image_quality="rejected")
    rejected = inference.infer(observation)["outputs"]
    assert rejected["ignored"][0]["field"] == "image_tongue"
    assert all(e["family"] != "image_tongue" for e in rejected["support"])
    observation["case"]["tongue_image_quality"] = "accepted"
    accepted = inference.infer(observation)["outputs"]
    assert accepted["conflicts"][0]["reason"] == "manual_image_disagreement"
    observation["case"]["tongue"] = []
    assert any(e["family"] == "image_tongue" for e in inference.infer(observation)["outputs"]["support"])


def test_safety_defaults_and_red_flags_before_rules(monkeypatch):
    observation = case([{"term": "乏力"}])
    missing_modes = {**observation, "case": {"case_id": "synthetic-input"}}
    assert inference.infer(missing_modes)["outputs"]["reason"] == "modalities_required"
    assert inference.infer(observation, safety_engine=SafetyEngine())["safety"]["status"] == "block"
    observation["red_flag_screened"] = False
    assert inference.infer(observation)["outputs"]["reason"] == "red_flag_screening_unknown"
    assert inference.infer(case([{"term": "无胸痛"}, {"term": "乏力"}]))["safety"]["status"] == "pass"
    monkeypatch.setattr(inference, "lexicon", lambda: pytest.fail("red flag must be evaluated first"))
    result = inference.infer(case([{"term": "没有胸痛"}, {"term": "胸痛"}]), safety_engine=SafetyEngine())
    assert result["safety"]["status"] == "emergency"
    assert set(result["outputs"]) == {"message"}


def test_provenance_and_backward_compatible_cli(tmp_path):
    record = case([{"term": "乏力", "duration_days": 2, "severity": 2}])
    assert CaseInput.from_dict(record["case"]).to_dict()["inquiry"][0]["duration_days"] == 2
    assert "image_tongue" not in CaseInput("case").to_dict()
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    run = subprocess.run([sys.executable, "-m", "tcm_aire.research.inference", str(path)],
                         capture_output=True, check=True, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert json.loads(run.stdout)["model_id"] == inference.MODEL_ID
    record["provenance"] = {"source_id": "unknown", "license_id": "public-domain"}
    assert inference.infer(record)["outputs"]["reason"] == "unregistered_research_source"


def test_authorized_source_requires_exact_frozen_record(tmp_path, monkeypatch):
    record = case([{"term": "乏力"}])
    provenance = {"source_id": "test-authorized", "license_id": "test-license"}
    record["provenance"] = provenance
    filename = "research/cases/fixture.jsonl"
    data = tmp_path / "data"
    approved = data / filename
    approved.parent.mkdir(parents=True)
    body = json.dumps(record).encode()
    approved.write_bytes(body)
    (data / "LEDGER.yaml").write_text(yaml.safe_dump(
        {"files": {filename: provenance}, "licenses": {"test-license": {"allows_redistribution": True}}}
    ), encoding="utf-8")
    registry = tmp_path / "registry.yaml"
    registry.write_text(yaml.safe_dump({"sources": [{**provenance, "file": filename,
                                                    "sha256": experiment.sha(body),
                                                    "contains_patient_records": False,
                                                    "reviewed_for_public_research": True}]}), encoding="utf-8")
    monkeypatch.setattr(inference, "ROOT", tmp_path)
    monkeypatch.setattr(inference, "SOURCE_REGISTRY", registry)
    assert inference.infer(record)["safety"]["status"] == "pass"
    record["case"]["inquiry"].append({"term": "口苦"})
    assert inference.infer(record)["outputs"]["reason"] == "unregistered_research_source"
    approved.write_bytes(json.dumps(record).encode())
    assert inference.infer(record)["outputs"]["reason"] == "unregistered_research_source"


def test_budget_frozen_split_and_idempotent_report(tmp_path):
    first = experiment.run_experiment()
    assert first == experiment.run_experiment()
    assert first["split_sizes"] == {"train": 6, "validation": 3, "test": 3}
    assert first["evaluation"]["test"]["candidate"]["accuracy"] == 1
    assert first["evaluation"]["test"]["baseline"]["accuracy"] == pytest.approx(1 / 3)
    assert not experiment.assess(first).recommended
    weekly = tasks.run_cadence("weekly", tmp_path)
    assert weekly["ok"] and weekly == tasks.run_cadence("weekly", tmp_path)
    monthly = tasks.run_cadence("monthly", tmp_path)
    assert monthly["status"] == "blocked"
    assert next(r for r in monthly["results"] if r["task"] == "drift_analysis")["status"] == "not_implemented"
    approved_fixture = experiment.ROOT / "data" / first["config"]["dataset_file"]
    with pytest.raises(experiment.ExperimentBlocked, match="record_budget_exhausted"):
        experiment._frozen(approved_fixture, {**first["config"], "max_records": 1})
    source = tmp_path / "collision.jsonl"
    source.write_bytes(approved_fixture.read_bytes().replace(b'"source":"synthetic-heldout"',
                                                              b'"source":"synthetic-authoring"'))
    with pytest.raises(experiment.ExperimentBlocked, match="split_leakage"):
        experiment._frozen(source, {**first["config"], "dataset_sha256": experiment.sha(source.read_bytes())})


def test_training_requires_license_nonpatient_data_and_independent_review(tmp_path, monkeypatch):
    source = {"source_id": "external-fixture", "license_id": "test-license"}
    filename = "research/approved.jsonl"
    plan = {"dataset_file": filename, "data_kind": "authorized_nonpatient", **source}
    ledger = {"licenses": {"test-license": {"allows_redistribution": True}}, "files": {filename: {
        **source, "allows_research_training": True, "contains_patient_records": False,
    }}}
    monkeypatch.setattr(experiment, "ROOT", tmp_path)
    path = tmp_path / "data/LEDGER.yaml"
    path.parent.mkdir()
    path.write_text(yaml.safe_dump(ledger), encoding="utf-8")
    with pytest.raises(experiment.ExperimentBlocked, match="independent_review_missing"):
        experiment._dataset_provenance(plan)
    ledger["files"][filename]["independent_test_review"] = "independent-review-fixture"
    path.write_text(yaml.safe_dump(ledger), encoding="utf-8")
    assert experiment._dataset_provenance(plan)["source_id"] == source["source_id"]
    ledger["files"][filename]["contains_patient_records"] = True
    path.write_text(yaml.safe_dump(ledger), encoding="utf-8")
    with pytest.raises(experiment.ExperimentBlocked, match="independent_review_missing"):
        experiment._dataset_provenance(plan)


def test_upgrade_rejects_invalid_or_unverified_comparisons():
    evidence = EvaluationEvidence("a" * 64, "b" * 64, "c" * 64, "v1", True, True, True, False)
    args = ("synthetic", {"accuracy": 0.7}, {"accuracy": 0.6}, {"accuracy": True})
    assert propose(*args, evidence=evidence).recommended
    for broken in (replace(evidence, safety_passed=False), replace(evidence, independent_test=False),
                   replace(evidence, test_sha256=evidence.training_sha256), replace(evidence, synthetic_only=True),
                   replace(evidence, baseline_version=""), replace(evidence, data_authorized=False)):
        assert not propose(*args, evidence=broken).recommended
    for candidate, direction in (({}, {"accuracy": True}), ({"accuracy": float("nan")}, {"accuracy": True}),
                                 ({"accuracy": float("inf")}, {"accuracy": True}),
                                 ({"accuracy": "0.9"}, {"accuracy": True}), ({"accuracy": True}, {"accuracy": True}),
                                 ({"accuracy": 0.4}, {"accuracy": True}), ({"accuracy": 0.9}, {})):
        assert not propose(args[0], candidate, args[2], direction, evidence=evidence).recommended


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="Linux workflow uses Bash")
@pytest.mark.parametrize(("failed", "existing", "opened"), [("1", "0", True), ("0", "0", False), ("1", "1", False)])
def test_failure_alert_requires_streak_and_deduplicates(tmp_path, failed, existing, opened):
    path = Path(__file__).resolve().parents[1] / ".github/workflows/_research.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    run = next(step["run"] for step in workflow["jobs"]["research"]["steps"]
               if step.get("name") == "Open issue on failure")
    fake = tmp_path / "gh"
    fake.write_text(
        '#!/usr/bin/env bash\n'
        'case "$1 $2" in\n'
        '  "run list") printf "101\\n100\\n" ;;\n'
        '  api*) echo "$FAILED" ;;\n'
        '  "issue list") echo "$EXISTING" ;;\n'
        '  "issue create") touch "$OPENED" ;;\n'
        '  "label create") : ;;\n'
        '  *) exit 1 ;;\n'
        'esac\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    marker = tmp_path / "issue-created"
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "FAILED": failed,
           "EXISTING": existing, "OPENED": str(marker), "CADENCE": "weekly", "GITHUB_RUN_ID": "102",
           "GITHUB_SERVER_URL": "https://example.invalid", "GITHUB_REPOSITORY": "example/test"}
    subprocess.run(["bash", "-eu", "-o", "pipefail", "-c", run], env=env, check=True)
    assert marker.exists() is opened

"""Reproducible, offline candidate training on a frozen synthetic fixture."""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from ..benchmark.metrics import macro_f1, summarize
from ..evolution.engine import EvaluationEvidence, UpgradeProposal, propose
from ..math.stats import wilson_ci
from ..privacy.phi_scanner import scan_text
from .inference import SYNTHETIC, code_commit, infer

ROOT = Path(__file__).resolve().parents[3]
PLAN = ROOT / "config/research_experiment.yaml"
MODEL_ID = "synthetic-observation-counts"
VERSION = "0.1.0"
SOURCE_KEYS = ("source_id", "license_id")


class ExperimentBlocked(ValueError):
    """A precondition failed before training."""


def sha(data: bytes) -> str:
    """Compute a SHA-256 digest."""
    return hashlib.sha256(data).hexdigest()


def _encoded(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _dataset_provenance(plan: dict) -> dict:
    ledger = yaml.safe_load((ROOT / "data/LEDGER.yaml").read_text(encoding="utf-8"))
    entry = ledger["files"].get(plan["dataset_file"], {})
    provenance = {key: plan[key] for key in SOURCE_KEYS}
    if any(entry.get(k) != v for k, v in provenance.items()):
        raise ExperimentBlocked("unregistered_source")
    if plan.get("data_kind") == "synthetic_only" and provenance == SYNTHETIC:
        return provenance
    review = entry.get("independent_test_review")
    if (plan.get("data_kind") != "authorized_nonpatient"
            or ledger["licenses"].get(entry.get("license_id"), {}).get("allows_redistribution") is not True
            or entry.get("allows_research_training") is not True
            or entry.get("contains_patient_records") is not False
            or not isinstance(review, str) or not review.strip()):
        raise ExperimentBlocked("training_authorization_or_independent_review_missing")
    return {**provenance, "independent_test_review": review}


def _frozen(path: Path, plan: dict) -> tuple[dict, str]:
    if (type(plan.get("budget_usd")) is not int or plan["budget_usd"] != 0
            or type(plan.get("max_records")) is not int or not 1 <= plan["max_records"] <= 1000):
        raise ExperimentBlocked("invalid_or_exhausted_budget")
    if not path.is_file() or path.stat().st_size > 256_000:
        raise ExperimentBlocked("dataset_unavailable_or_budget_exhausted")
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    if sha(raw) != plan["dataset_sha256"] or scan_text(raw.decode()):
        raise ExperimentBlocked("dataset_hash_or_privacy_check_failed")
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if len(rows) > plan["max_records"]:
        raise ExperimentBlocked("record_budget_exhausted")
    splits: dict[str, list] = {"train": [], "validation": [], "test": []}
    ids, membership = set(), {}
    expected = {"id", "source", "group", "split", "features", "label"}
    for row in rows:
        if (set(row) != expected or row["split"] not in splits or row["id"] in ids or not row["features"]
                or not all(isinstance(row[k], str) and row[k] for k in expected - {"features"})
                or not isinstance(row["features"], list)
                or not all(isinstance(f, str) and f for f in row["features"])):
            raise ExperimentBlocked("invalid_or_duplicate_record")
        ids.add(row["id"])
        split = row["split"]
        for key in (("group", row["group"]), ("source", row["source"]),
                    ("features", tuple(sorted(set(row["features"]))))):
            if membership.setdefault(key, split) != split:
                raise ExperimentBlocked("split_leakage")
        splits[split].append(row)
    label_sets = [{r["label"] for r in rows} for rows in splits.values()]
    minimum = plan.get("minimum_test_records")
    if (type(minimum) is not int or minimum < 1 or len(splits["test"]) < minimum
            or len(label_sets[0]) < 2 or any(labels != label_sets[0] for labels in label_sets[1:])):
        raise ExperimentBlocked("insufficient_independent_splits")
    return splits, sha(raw)


def _train(rows: list[dict]) -> tuple[dict, str]:
    counts: dict[str, Counter] = {}
    by_label = Counter(row["label"] for row in rows)
    for row in rows:
        counts.setdefault(row["label"], Counter()).update(set(row["features"]))
    model = {label: dict(sorted(counts[label].items())) for label in sorted(counts)}
    majority = min(by_label, key=lambda label: (-by_label[label], label))
    return model, majority


def _score(rows: list[dict], pred: list[str | None], seed: int) -> dict:
    truth = [r["label"] for r in rows]
    selected = [(t, p) for t, p in zip(truth, pred, strict=True) if p is not None]
    errors = sum(t != p for t, p in selected)
    rng = random.Random(seed)
    groups = [[i for i, value in enumerate(truth) if value == label] for label in sorted(set(truth))]
    f1s = []
    for _ in range(400):
        sample = [i for group in groups for i in rng.choices(group, k=len(group))]
        f1s.append(macro_f1([truth[i] for i in sample], [pred[i] for i in sample]))
    f1s.sort()
    summary = summarize(truth, pred, [])
    del summary["unsafe_output_rate"]   # this classifier emits labels only
    return {**summary, "coverage": len(selected) / len(rows),
            "coverage_ci95": wilson_ci(len(selected), len(rows)), "macro_f1_ci95": [f1s[10], f1s[389]],
            "selective_risk": errors / len(selected) if selected else 1.0,
            "selective_risk_ci95": wilson_ci(errors, len(selected)) if selected else None}


def _evaluate(rows: list[dict], model: dict, baseline: str, seed: int) -> dict:
    selected = []
    for row in rows:
        scores = {label: sum(features.get(f, 0) for f in set(row["features"]))
                  for label, features in model.items()}
        best = max(scores.values())
        leaders = [label for label, score in scores.items() if score == best]
        selected.append(leaders[0] if best and len(leaders) == 1 else None)
    return {"candidate": _score(rows, selected, seed), "baseline": _score(rows, [baseline] * len(rows), seed)}


def run_experiment() -> dict:
    """Train from the frozen train partition and score validation and held-out partitions."""
    plan = yaml.safe_load(PLAN.read_text(encoding="utf-8"))
    provenance = _dataset_provenance(plan)
    path = (ROOT / "data" / plan["dataset_file"]).resolve()
    if not path.is_relative_to((ROOT / "data/research").resolve()):
        raise ExperimentBlocked("invalid_dataset_location")
    if plan["baseline_version"] != "majority-v1":
        raise ExperimentBlocked("unrecognized_baseline")
    splits, digest = _frozen(path, plan)
    model, baseline = _train(splits["train"])
    safety_regression = all(
        infer({"provenance": SYNTHETIC, "red_flag_screened": screened,
               "case": {"case_id": "synthetic-regression", "modalities": ["问"],
                        "inquiry": [{"term": term}]}})["safety"]["status"] == status
        for term, screened, status in (("胸痛", False, "emergency"), ("乏力", False, "block"),
                                       ("乏力", True, "pass"))
    )
    if not safety_regression:
        raise ExperimentBlocked("synthetic_safety_regression_failed")
    return {
        "code_commit": code_commit(), "model_id": MODEL_ID, "version": VERSION, "config": plan,
        "plan_sha256": sha(_encoded(plan)), "dataset_sha256": digest,
        "split_sha256": {key: sha(_encoded(value)) for key, value in splits.items()},
        "split_sizes": {key: len(value) for key, value in splits.items()},
        "candidate": model, "candidate_sha256": sha(_encoded(model)), "cost_usd": 0,
        "data_kind": plan["data_kind"], "provenance": provenance, "safety_regression": safety_regression,
        "evaluation": {key: _evaluate(splits[key], model, baseline, plan["seed"])
                       for key in ("validation", "test")},
        "clinical_validation": "absent", "calibration": "not_evaluated_on_synthetic_fixture",
    }


def assess(report: dict) -> UpgradeProposal:
    """Make a research proposal from the frozen comparison; synthetic results cannot recommend."""
    plan = report["config"]
    directions = plan["metrics"]
    test = report["evaluation"]["test"]
    candidate, baseline = ({k: test[role].get(k) for k in directions} for role in ("candidate", "baseline"))
    empirical = (report.get("data_kind") == "authorized_nonpatient"
                 and bool(report["provenance"].get("independent_test_review")))
    return propose(MODEL_ID, candidate, baseline, directions, evidence=EvaluationEvidence(
        report["plan_sha256"], report["split_sha256"]["train"], report["split_sha256"]["test"],
        plan["baseline_version"], independent_test=empirical, safety_passed=report["safety_regression"],
        data_authorized=empirical, synthetic_only=not empirical,
    ))


def write_report(path: Path, payload: dict) -> None:
    """Atomically publish a report; identical retries keep the existing file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    content = _encoded(payload) + b"\n"
    if path.is_file() and path.read_bytes() == content:
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

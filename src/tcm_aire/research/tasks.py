"""每日 / 每周 / 每月自动研究任务入口。

用法：python -m tcm_aire.research.tasks {daily|weekly|monthly} [--out reports]
任务清单在 config/research_schedule.yaml 中定义；结果写入 reports/<cadence>/<日期>.json，
供看板读取。无法执行的任务显式标注为阻塞或尚未实现。
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

from .experiment import ExperimentBlocked, assess, run_experiment, sha, write_report
from .inference import code_commit, infer

ROOT = Path(__file__).resolve().parents[3]


def _task_math_regression() -> dict:
    from ..math import bayes, dynamics, stats
    post = bayes.naive_bayes_posterior({"A": 0.5, "B": 0.5}, {"A": {"x": 0.9}, "B": {"x": 0.1}}, {"x"})
    pi = dynamics.stationary({"a": {"a": 0.9, "b": 0.1}, "b": {"a": 0.5, "b": 0.5}})
    lo, hi = stats.wilson_ci(50, 100)
    ok = abs(post["A"] - 0.9) < 1e-6 and abs(pi["a"] - 5 / 6) < 1e-6 and lo < 0.5 < hi
    return {"ok": ok}


def _task_schema_check() -> dict:
    from ..governance.registry import connect
    with closing(connect(":memory:")) as con:
        n = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    return {"ok": n >= 20, "tables": n}


def _task_phi_scan() -> dict:
    from ..privacy.phi_scanner import scan_path
    hits = scan_path(ROOT / "data") if (ROOT / "data").exists() else []
    return {"ok": not hits, "findings": len(hits)}


def _task_sources() -> dict:
    ledger = yaml.safe_load((ROOT / "data/LEDGER.yaml").read_text(encoding="utf-8"))
    receipts = []
    for path in sorted((ROOT / "data/classics").glob("*/MANIFEST.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for name, expected in manifest["sha256"].items():
            file = path.parent / name
            key = file.relative_to(ROOT / "data").as_posix()
            entry = ledger["files"].get(key, {})
            allowed = ledger["licenses"].get(entry.get("license_id"), {}).get("allows_redistribution")
            if not entry.get("source_id") or allowed is not True:
                return {"ok": False, "reason": "unregistered_or_unlicensed_source", "file": key}
            if sha(file.read_bytes().replace(b"\r\n", b"\n")) != expected:
                return {"ok": False, "reason": "source_hash_mismatch", "file": key}
            receipts.append({"source_id": entry["source_id"], "license_id": entry["license_id"], "sha256": expected})
    return {"ok": bool(receipts), "sources": receipts}


def _task_knowledge() -> dict:
    from ..governance.registry import connect
    from ..knowledge.load_zhongjing import load_all

    with closing(connect()) as con:
        counts = load_all(con)
        ok = (all(counts.values()) and con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
              and con.execute("PRAGMA foreign_key_check").fetchone() is None)
    return {"ok": ok, "counts": counts}


def _task_safety() -> dict:
    from .inference import SYNTHETIC

    statuses = {
        case: infer({"provenance": SYNTHETIC, "red_flag_screened": screened,
                     "case": {"case_id": "synthetic", "modalities": ["问"],
                              "inquiry": [{"term": term}]}})["safety"]["status"]
        for case, term, screened in (("red_flag", "胸痛", False), ("unknown_screen", "乏力", False),
                                     ("research_only", "乏力", True))
    }
    return {"ok": statuses == {"red_flag": "emergency", "unknown_screen": "block", "research_only": "pass"},
            "checks": statuses}


TASKS = {
    "math_regression": _task_math_regression,
    "schema_check": _task_schema_check,
    "phi_scan": _task_phi_scan,
    "registered_source_scan": _task_sources,
    "knowledge_consistency": _task_knowledge,
    "safety_rule_regression": _task_safety,
    "literature_collect": lambda: {"ok": False, "status": "blocked", "reason": "no_approved_external_feed"},
    "full_validation": lambda: {"ok": False, "status": "blocked", "reason": "no_independent_empirical_data"},
}


def run_cadence(cadence: str, out: Path) -> dict:
    """Run a configured cadence and atomically replace its dated research report."""
    schedule = yaml.safe_load((ROOT / "config" / "research_schedule.yaml").read_text(encoding="utf-8"))
    results = []
    experiment = None
    for task in schedule[cadence]:
        try:
            if task in ("syndrome_retrain_research", "upgrade_proposal"):
                if any(r["status"] == "failed" for r in results):
                    raise ExperimentBlocked("prerequisite_failed")
                if experiment is None:
                    experiment = run_experiment()
                if task == "syndrome_retrain_research":
                    res = {"ok": True, "experiment": experiment}
                else:
                    proposal = asdict(assess(experiment))
                    del proposal["created_at"]
                    res = {"ok": proposal["recommended"], "proposal": proposal,
                           "experiment": experiment, "status": "completed" if proposal["recommended"] else "blocked"}
            elif task in TASKS:
                res = TASKS[task]()
            else:
                res = {"ok": False, "status": "not_implemented", "reason": "no_task_handler"}
        except ExperimentBlocked as exc:
            res = {"ok": False, "status": "blocked", "reason": str(exc)}
        except Exception as exc:  # noqa: BLE001 - reports never include input values from exceptions
            res = {"ok": False, "error_type": type(exc).__name__}
        res.setdefault("status", "completed" if res["ok"] else "failed")
        res["task"] = task
        results.append(res)
    statuses = {r["status"] for r in results}
    state = "failed" if "failed" in statuses else "completed" if statuses == {"completed"} else "blocked"
    report = {
        "cadence": cadence,
        "code_commit": code_commit(),
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "ok": state == "completed",
        "status": state,
        "results": results,
    }
    report = json.loads(json.dumps(report, allow_nan=False))
    path = out / cadence / f"{report['generated_at'][:10]}.json"
    if path.is_file():
        previous = json.loads(path.read_text(encoding="utf-8"))
        if report == {**previous, "generated_at": report["generated_at"]}:
            return previous
    write_report(path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    """Return 1 for failures and 2 for incomplete work."""
    ap = argparse.ArgumentParser()
    ap.add_argument("cadence", choices=["daily", "weekly", "monthly"])
    ap.add_argument("--out", default=str(ROOT / "reports"))
    a = ap.parse_args(argv)
    report = run_cadence(a.cadence, Path(a.out))
    print(json.dumps({"cadence": report["cadence"], "ok": report["ok"], "status": report["status"]}))
    return {"completed": 0, "failed": 1, "blocked": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())

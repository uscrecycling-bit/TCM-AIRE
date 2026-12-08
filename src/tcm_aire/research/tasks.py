"""每日 / 每周 / 每月自动研究任务入口。

用法：python -m tcm_aire.research.tasks {daily|weekly|monthly} [--out reports]
任务清单在 config/research_schedule.yaml 中定义；结果写入 reports/<cadence>/<日期>.json，
供看板读取。V1.0 中各任务为可运行的骨架，采集/训练类任务在 V1.1+ 接入真实数据源。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import traceback
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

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
    con = connect(":memory:")
    n = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    return {"ok": n >= 20, "tables": n}


def _task_phi_scan() -> dict:
    from ..privacy.phi_scanner import scan_path
    hits = scan_path(ROOT / "data") if (ROOT / "data").exists() else []
    return {"ok": not hits, "findings": len(hits)}


def _task_knowledge_consistency(snapshot: Path) -> dict:
    from ..governance.registry import connect
    from ..knowledge.load_classics import DATA, load

    manifest = json.loads((DATA / "MANIFEST.json").read_text(encoding="utf-8"))
    for name in ("clauses.jsonl", "formulas.jsonl", "herbs.jsonl"):
        content = (DATA / name).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(content).hexdigest() != manifest["sha256"][name]:
            raise ValueError(f"Classics manifest hash mismatch: {name}")

    with TemporaryDirectory(dir=snapshot.parent) as directory:
        candidate = Path(directory) / snapshot.name
        with closing(connect(candidate)) as con:
            counts = load(con)
            if counts["clauses"] != manifest["counts"]["clauses"] or not counts["clauses"]:
                raise ValueError("Imported clause count does not match the classics manifest")
            if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite integrity check failed")
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("SQLite foreign key check failed")
        with candidate.open("rb") as fh:
            digest = hashlib.file_digest(fh, "sha256").hexdigest()
        candidate.replace(snapshot)

    return {"ok": True, "counts": counts, "sha256": digest, "source": manifest["source"],
            "license": manifest["license"], "snapshot": snapshot.name}


def _task_placeholder(name: str):
    def run() -> dict:
        return {"ok": True, "note": f"{name}: V1.0 骨架，V1.1+ 接入"}
    return run


TASKS = {
    "math_regression": _task_math_regression,
    "schema_check": _task_schema_check,
    "phi_scan": _task_phi_scan,
}


def run_cadence(cadence: str, out: Path) -> dict:
    """Run the configured research tasks and write their report."""
    schedule = yaml.safe_load((ROOT / "config" / "research_schedule.yaml").read_text(encoding="utf-8"))
    d = out / cadence
    d.mkdir(parents=True, exist_ok=True)
    tasks = {**TASKS, "knowledge_consistency": lambda: _task_knowledge_consistency(d / "knowledge.sqlite")}
    results = []
    for task in schedule[cadence]:
        fn = tasks.get(task, _task_placeholder(task))
        t0 = time.time()
        try:
            res = fn()
        except Exception:  # noqa: BLE001 - 记录失败而非中断整个批次
            res = {"ok": False, "error": traceback.format_exc(limit=2)}
        res.update(task=task, seconds=round(time.time() - t0, 3))
        results.append(res)
    report = {
        "cadence": cadence,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "ok": all(r["ok"] for r in results),
        "results": results,
    }
    (d / f"{report['generated_at'][:10]}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cadence", choices=["daily", "weekly", "monthly"])
    ap.add_argument("--out", default=str(ROOT / "reports"))
    a = ap.parse_args(argv)
    report = run_cadence(a.cadence, Path(a.out))
    print(json.dumps({"cadence": report["cadence"], "ok": report["ok"]}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

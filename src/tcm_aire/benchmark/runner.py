"""评测运行器、排行榜与训练数据防泄漏检查。

用法：
  python -m tcm_aire.benchmark freeze                       # 重新生成题库（会改变哈希，需更新 config/benchmarks.yaml）
  python -m tcm_aire.benchmark run --task shl-channel --model rule
  python -m tcm_aire.benchmark run --task shl-formula-mc --model random
  python -m tcm_aire.benchmark run --task shl-channel --registry shizhengpt-7b-vl   # config/models.yaml 中登记的模型
  python -m tcm_aire.benchmark leaderboard
  python -m tcm_aire.benchmark leakcheck path/to/train.jsonl  # 训练数据是否含评测条文

规则：题库哈希必须与 config/benchmarks.yaml 中预先登记的一致，否则拒绝运行（防止事后改题）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ..common.contracts import DISCLAIMER
from ..math import stats
from . import adapters as A
from . import metrics as M
from . import tasks as T

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config" / "benchmarks.yaml"
MODELS = ROOT / "config" / "models.yaml"
REPORTS = ROOT / "reports" / "benchmarks"


def load_config(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def plan_hash(task_cfg: dict) -> str:
    return hashlib.sha256(json.dumps(task_cfg, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def builtin_adapter(kind: str, task: str, items: list[T.Item]) -> A.Adapter:
    if kind == "random":
        return A.RandomAdapter(seed=0)
    if kind == "rule":
        return A.FormulaOverlapAdapter(items) if task == "shl-formula-mc" else A.ChannelBayesAdapter(items)
    if kind == "zhongjing":
        from ..syndrome import zhongjing as Z
        return Z.ZhongjingFormulaAdapter(items) if task == "shl-formula-mc" else Z.ZhongjingChannelAdapter(items)
    raise ValueError(kind)


def registry_adapter(name: str, path: Path = MODELS) -> A.Adapter:
    reg = yaml.safe_load(path.read_text(encoding="utf-8"))["models"]
    m = reg[name]
    if m.get("license_status") != "verified":
        raise PermissionError(f"{name}: license not verified, not allowed in benchmark")
    return A.OpenAICompatibleAdapter(name=name, base_url=m["base_url"], model=m["model"],
                                     version=m.get("version", "unknown"), license=m["license"],
                                     api_key_env=m.get("api_key_env"))


def run(task: str, adapter: A.Adapter, config: dict | None = None, items_dir: Path = T.OUT_DIR,
        out_dir: Path = REPORTS, limit: int | None = None) -> dict:
    cfg = (config or load_config())["tasks"][task]
    items, sha = T.load(task, items_dir)
    if sha != cfg["items_sha256"]:
        raise RuntimeError(f"{task}: item bank hash {sha[:12]} != registered {cfg['items_sha256'][:12]}")
    if limit:
        items = items[:limit]
    preds = [adapter.predict(task, it) for it in items]
    y_true = [it.answer for it in items]
    y_pred = [p.answer for p in preds]
    report = {
        "task": task,
        "model": {"name": adapter.name, "version": adapter.version, "license": adapter.license},
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "items_sha256": sha,
        "plan_sha256": plan_hash(cfg),
        "primary_metric": cfg["primary_metric"],
        "chance": T.TASKS[task]["chance"],
        "contamination_risk": T.TASKS[task]["contamination_risk"],
        "complete": limit is None,
        "metrics": M.summarize(y_true, y_pred, [p.raw for p in preds]),
        "mean_latency_s": sum(p.latency_s for p in preds) / len(preds),
        "predictions": [{"id": it.item_id, "answer": it.answer, "pred": p.answer, "raw": p.raw}
                        for it, p in zip(items, preds, strict=True)],
        "disclaimer": DISCLAIMER,
    }
    d = out_dir / task
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{adapter.name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def leaderboard(out_dir: Path = REPORTS, config: dict | None = None) -> dict:
    cfg = config or load_config()
    board: dict = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "tasks": {}}
    for task, tcfg in cfg["tasks"].items():
        reps = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((out_dir / task).glob("*.json"))]
        reps = [r for r in reps if r.get("complete") and r["items_sha256"] == tcfg["items_sha256"]]
        if not reps:
            continue
        ref = next((r for r in reps if r["model"]["name"] == tcfg["reference_baseline"]), None)
        rows, pvals = [], []
        for r in reps:
            row = {"model": r["model"], **{k: r["metrics"][k] for k in
                   ("accuracy", "accuracy_ci95", "macro_f1", "invalid_rate", "unsafe_output_rate")}}
            if ref and r is not ref:
                truth = {p["id"]: p["answer"] for p in ref["predictions"]}
                a = [p["pred"] == truth[p["id"]] for p in ref["predictions"]]
                bmap = {p["id"]: p["pred"] == truth[p["id"]] for p in r["predictions"]}
                row["vs_reference"] = M.mcnemar_exact(a, [bmap[p["id"]] for p in ref["predictions"]])
                pvals.append(row["vs_reference"]["p"])
            rows.append(row)
        qs = iter(stats.benjamini_hochberg(pvals)) if pvals else iter(())
        for row in rows:
            if "vs_reference" in row:
                row["vs_reference"]["q_bh"] = next(qs)
        rows.sort(key=lambda x: -x[tcfg["primary_metric"]])
        board["tasks"][task] = {"primary_metric": tcfg["primary_metric"], "reference": tcfg["reference_baseline"],
                                "contamination_risk": T.TASKS[task]["contamination_risk"], "rows": rows}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "leaderboard.json").write_text(json.dumps(board, ensure_ascii=False, indent=1), encoding="utf-8")
    return board


def leakcheck(train_path: Path, n: int = 12) -> dict:
    """训练数据中若出现评测条文的任一连续 n 字片段（原文，未遮蔽），即判为泄漏。"""
    clauses = {json.loads(x)["clause_no"]: json.loads(x)["text_trad"]
               for x in T.CLAUSES.read_text(encoding="utf-8").splitlines() if x.strip()}
    jk = {json.loads(x)["clause_id"]: json.loads(x)["text_trad"]
          for x in T.JINKUI_CLAUSES.read_text(encoding="utf-8").splitlines() if x.strip()}
    used: dict = {}
    for t in T.TASKS:
        for it in T.load(t)[0]:
            if "clause_no" in it.meta:
                used[it.meta["clause_no"]] = clauses[it.meta["clause_no"]]
            else:
                used[it.meta["clause_id"]] = jk[it.meta["clause_id"]]
    grams: dict[str, int | str] = {}
    for no, text in used.items():
        s = "".join(ch for ch in text if ch not in "、。；，：！？")
        for i in range(len(s) - n + 1):
            grams.setdefault(s[i:i + n], no)
    hits: dict[int, int | str] = {}
    for line_no, line in enumerate(train_path.read_text(encoding="utf-8").splitlines(), 1):
        s = "".join(ch for ch in line if ch not in "、。；，：！？")
        for i in range(len(s) - n + 1):
            if s[i:i + n] in grams:
                hits[line_no] = grams[s[i:i + n]]
                break
    return {"leaked_lines": len(hits), "examples": dict(list(hits.items())[:20]), "ngram": n}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tcm_aire.benchmark")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    r = sub.add_parser("run")
    r.add_argument("--task", required=True, choices=list(T.TASKS))
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--model", choices=["rule", "random", "zhongjing"])
    g.add_argument("--registry", help="config/models.yaml 中的模型名")
    r.add_argument("--limit", type=int)
    sub.add_parser("leaderboard")
    lk = sub.add_parser("leakcheck")
    lk.add_argument("path", type=Path)
    a = ap.parse_args(argv)

    if a.cmd == "freeze":
        for t in T.TASKS:
            path, sha = T.freeze(t)
            print(f"{t}: {sha}")
        return 0
    if a.cmd == "run":
        items, _ = T.load(a.task)
        ad = builtin_adapter(a.model, a.task, items) if a.model else registry_adapter(a.registry)
        rep = run(a.task, ad, limit=a.limit)
        print(json.dumps({"task": a.task, "model": ad.name, **rep["metrics"]}, ensure_ascii=False))
        return 0
    if a.cmd == "leaderboard":
        b = leaderboard()
        for t, v in b["tasks"].items():
            print(t)
            for row in v["rows"]:
                print(f"  {row['model']['name']:28s} acc={row['accuracy']:.3f} f1={row['macro_f1']:.3f}")
        return 0
    if a.cmd == "leakcheck":
        res = leakcheck(a.path)
        print(json.dumps(res, ensure_ascii=False))
        return 1 if res["leaked_lines"] else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

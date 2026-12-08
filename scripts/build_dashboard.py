"""生成静态研究看板 dashboard/index.html（GitHub Pages 发布）。

数据来源：reports/<cadence>/*.json、database/registry.sqlite（若存在）、config/。
"""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
OUT = ROOT / "dashboard" / "index.html"
MODULES = [
    ("M1", "中医知识数据库", "knowledge"), ("M2", "中医数学研究库", "math"),
    ("M3", "辨证推理模型", "syndrome"), ("M4", "病机演变模型", "pathogenesis"),
    ("M5", "中药与方剂研究模型", "formula"), ("M6", "现代医学与医疗安全模型", "safety"),
    ("M7", "临床疗效验证引擎", "validation"), ("M8", "自主学习与进化引擎", "evolution"),
]


def latest_reports() -> dict[str, dict]:
    out = {}
    for cad in ("daily", "weekly", "monthly"):
        files = sorted((REPORTS / cad).glob("*.json")) if (REPORTS / cad).exists() else []
        if files:
            out[cad] = json.loads(files[-1].read_text(encoding="utf-8"))
    return out


def history(cadence: str, n: int = 30) -> list[tuple[str, str]]:
    d = REPORTS / cadence
    files = sorted(d.glob("*.json"))[-n:] if d.exists() else []
    return [(f.stem, report_state(json.loads(f.read_text(encoding="utf-8")))) for f in files]


STATE_LABEL = {"completed": ("ok", "已完成"), "failed": ("fail", "失败"),
               "blocked": ("muted", "受阻"), "not_implemented": ("muted", "未实现")}


def report_state(report: dict) -> str:
    if report.get("note", "").find("骨架") >= 0:
        return "not_implemented"
    if "status" in report:
        return report["status"] if report["status"] in STATE_LABEL else "failed"
    if any(report_state(task) == "not_implemented" for task in report.get("results", [])):
        return "blocked"
    return "completed" if report.get("ok") else "failed"


def models() -> list[tuple]:
    db = ROOT / "database" / "registry.sqlite"
    if not db.exists():
        return []
    con = sqlite3.connect(db)
    return con.execute(
        "SELECT model_id, version, module, status, is_active, created_at FROM model_registry ORDER BY model_id, created_at"
    ).fetchall()


def module_version(pkg: str) -> str:
    p = ROOT / "src" / "tcm_aire" / pkg / "engine.py"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("VERSION"):
                return line.split("=")[1].strip().strip('"')
    return "framework"


def knowledge() -> str:
    rows = ""
    for m in sorted((ROOT / "data" / "classics").glob("*/MANIFEST.json")):
        d = json.loads(m.read_text(encoding="utf-8"))
        c = d["counts"]
        rows += (f"<tr><td>{esc(d['dataset'])}</td><td>{c.get('clauses', '')}</td><td>{c.get('formulas', '')}</td>"
                 f"<td>{c.get('herbs', '')}</td><td>{esc(d['license'])}</td><td>待專家複核</td></tr>")
    return rows or "<tr><td colspan='6' class='muted'>尚無知識數據</td></tr>"


def bench() -> str:
    f = ROOT / "reports" / "benchmarks" / "leaderboard.json"
    if not f.exists():
        return "<p class='muted'>尚无评测结果</p>"
    b = json.loads(f.read_text(encoding="utf-8"))
    out = ""
    for task, v in b["tasks"].items():
        rows = "".join(
            f"<tr><td>{esc(r['model']['name'])}</td><td>{r['accuracy']:.3f}</td>"
            f"<td>{r['accuracy_ci95'][0]:.2f}–{r['accuracy_ci95'][1]:.2f}</td><td>{r['macro_f1']:.3f}</td>"
            f"<td>{esc(r['model']['license'])}</td>"
            f"<td>{'参照' if 'vs_reference' not in r else 'q=' + format(r['vs_reference']['q_bh'], '.3g')}</td></tr>"
            for r in v["rows"])
        out += (f"<h3>{esc(task)} <span class='muted'>主指标 {esc(v['primary_metric'])} · 数据污染风险 "
                f"{esc(v['contamination_risk'])}</span></h3><table><tr><th>模型</th><th>准确率</th><th>95% CI</th>"
                f"<th>Macro-F1</th><th>许可证</th><th>与参照基线差异</th></tr>{rows}</table>")
    return out


def esc(x: object) -> str:
    return html.escape(str(x))


def render() -> str:
    reps = latest_reports()
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    cards = ""
    for cad, label in (("daily", "每日"), ("weekly", "每周"), ("monthly", "每月")):
        r = reps.get(cad)
        if r:
            state, description = STATE_LABEL[report_state(r)]
            rows = "".join(
                f"<li class='{style}'>{esc(t['task'])}<span>{meaning}</span></li>"
                for t in r["results"] for style, meaning in (STATE_LABEL[report_state(t)],)
            )
            dots = "".join(f"<i class='{STATE_LABEL[s][0]}' title='{esc(d)} {STATE_LABEL[s][1]}'></i>"
                           for d, s in history(cad))
            cards += (f"<section class='card'><h3>{label}研究 <b class='{state}'>{description}</b></h3>"
                      f"<p class='muted'>{esc(r['generated_at'])}</p><div class='dots'>{dots}</div><ul>{rows}</ul></section>")
        else:
            cards += f"<section class='card'><h3>{label}研究</h3><p class='muted'>尚无运行记录</p></section>"

    mods = "".join(
        f"<tr><td>{c}</td><td>{n}</td><td><code>{p}</code></td><td>{esc(module_version(p))}</td></tr>"
        for c, n, p in MODULES
    )
    ms = models()
    mrows = "".join(
        f"<tr><td>{esc(m[0])}</td><td>{esc(m[1])}</td><td>{esc(m[2])}</td>"
        f"<td><span class='st {esc(m[3])}'>{esc(m[3])}</span></td><td>{'●' if m[4] else ''}</td></tr>"
        for m in ms
    ) or "<tr><td colspan='5' class='muted'>尚无注册模型</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TCM-AIRE 研究看板</title>
<style>
:root{{--bg:#f7f6f2;--fg:#1d2321;--mut:#6b726f;--card:#fff;--line:#e4e2dc;--ok:#2f7d5b;--fail:#b4442f;--acc:#7a5c2e}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151816;--fg:#e8e6e1;--mut:#9aa19d;--card:#1e2220;--line:#2d322f}}}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.6 -apple-system,"PingFang SC","Noto Sans SC",sans-serif;background:var(--bg);color:var(--fg)}}
header{{padding:28px 20px 8px;max-width:1100px;margin:auto}}h1{{margin:0;font-size:24px}}h1 small{{color:var(--acc);font-weight:500;margin-left:8px}}
.banner{{max-width:1100px;margin:12px auto;padding:10px 20px;border-left:4px solid var(--fail);background:var(--card)}}
main{{max-width:1100px;margin:auto;padding:0 20px 40px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}h2{{font-size:17px;margin:28px 0 10px}}h3{{margin:0;font-size:15px;display:flex;justify-content:space-between}}
.muted{{color:var(--mut);font-size:13px;margin:4px 0}}ul{{list-style:none;padding:0;margin:8px 0 0}}li{{display:flex;justify-content:space-between;border-top:1px solid var(--line);padding:4px 0;font-size:13px}}
.ok{{color:var(--ok)}}.fail{{color:var(--fail)}}.dots{{display:flex;gap:3px;flex-wrap:wrap}}.dots i{{width:9px;height:9px;border-radius:2px;background:var(--ok)}}.dots i.fail{{background:var(--fail)}}
table{{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:14px}}td,th{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left}}th{{color:var(--mut);font-weight:500}}
.st{{padding:1px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}}.st.validated_research{{color:var(--ok)}}.st.rolled_back,.st.deprecated{{color:var(--mut)}}
</style></head><body>
<header><h1>TCM-AIRE<small>中医自主智能研究与治疗辅助引擎 · 研究看板</small></h1><p class="muted">更新于 {now}</p></header>
<div class="banner">研究用途，不构成诊疗建议。未经独立医学验证的模型禁止用于临床治疗。</div>
<main>
<h2>自动研究任务</h2><div class="grid">{cards}</div>
<h2>模型注册表</h2><table><tr><th>模型</th><th>版本</th><th>模块</th><th>状态</th><th>生效</th></tr>{mrows}</table>
<h2>模型评测排行榜</h2>{bench()}
<h2>知识库</h2><table><tr><th>数据集</th><th>条文</th><th>方剂</th><th>药物</th><th>授权</th><th>状态</th></tr>{knowledge()}</table>
<h2>模块</h2><table><tr><th>#</th><th>模块</th><th>包</th><th>版本</th></tr>{mods}</table>
</main></body></html>"""


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(), encoding="utf-8")
    print(f"dashboard written: {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

"""评测任务：从已入库、可追溯的数据生成固定题库。

内置任务（数据来自《伤寒论》宋本结构化数据，CC BY-SA 4.0）：
- shl-formula-mc   方证对应：给出条文（方名已遮蔽）与四诊信息，从 4 个候选方中选出原文所用之方
- shl-channel      六经归属：给出条文（六经名已遮蔽）与四诊信息，判断属太阳/阳明/少阳/太阴/少阴/厥阴

注意：《伤寒论》原文很可能出现在大模型的训练语料中，成绩可能偏高（数据污染），
报告中会标注 contamination_risk。题库按固定随机种子生成并记录 SHA-256，保证可复现。
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from ..common.case_schema import CaseInput, Finding

ROOT = Path(__file__).resolve().parents[3]
CLAUSES = ROOT / "data" / "classics" / "shanghanlun" / "clauses.jsonl"
FORMULAS = ROOT / "data" / "classics" / "shanghanlun" / "formulas.jsonl"
OUT_DIR = ROOT / "data" / "benchmarks"
POSITIVE = {"主之", "宜", "與", "可與"}
CHANNELS = ["太陽", "陽明", "少陽", "太陰", "少陰", "厥陰"]
LETTERS = "ABCD"


@dataclass
class Item:
    item_id: str
    task: str
    case: dict                   # CaseInput 的 dict
    options: dict[str, str]      # 选项字母 -> 选项文本
    answer: str                  # 正确选项字母
    meta: dict


def _rows(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def _case_from_clause(c: dict, narrative: str) -> CaseInput:
    tongue = [f for t in c.get("tongue", []) for f in t["features"]]
    return CaseInput(
        case_id=c["clause_id"],
        modalities=["望", "闻", "问", "切"],
        tongue=tongue,
        inquiry=[Finding(s["term"]) for s in c["symptoms"]],
        pulse=list(c["pulses"]),
        narrative=narrative,
    )


def _mask(text: str, words: list[str], token: str) -> str:
    for w in sorted(words, key=len, reverse=True):
        text = text.replace(w, token)
    return re.sub(r"方[一二三四五六七八九十百]+。?", "", text)   # 去掉“方一”等编号


def build_formula_mc(seed: int = 20261207) -> list[Item]:
    rng = random.Random(seed)
    clauses = _rows(CLAUSES)
    formula_names = [f["name_trad"] for f in _rows(FORMULAS)]
    by_channel: dict[str, set[str]] = {}
    items: list[Item] = []
    candidates = []
    for c in clauses:
        pos = {r["formula"] for r in c["formula_relations"] if r["relation"] in POSITIVE}
        if len(pos) == 1 and len(c["symptoms"]) + len(c["pulses"]) >= 2:
            f = pos.pop()
            if f in formula_names:
                candidates.append((c, f))
                by_channel.setdefault(c["channel"], set()).add(f)
    for c, answer_f in candidates:
        same = sorted(by_channel[c["channel"]] - {answer_f})
        other = sorted(set(formula_names) - {answer_f} - set(same))
        rng.shuffle(same)
        rng.shuffle(other)
        distractors = (same + other)[:3]          # 优先同经方剂作干扰项，更难
        opts = distractors + [answer_f]
        rng.shuffle(opts)
        letters = dict(zip(LETTERS, opts, strict=True))
        answer = next(k for k, v in letters.items() if v == answer_f)
        narrative = _mask(c["text_trad"], formula_names, "某方")
        items.append(Item(
            item_id=f"shl-formula-mc:{c['clause_no']:03d}", task="shl-formula-mc",
            case=asdict(_case_from_clause(c, narrative)), options=letters, answer=answer,
            meta={"clause_no": c["clause_no"], "channel": c["channel"], "answer_formula": answer_f,
                  "source_id": c["source_id"], "license_id": c["license_id"]},
        ))
    return items


def build_channel(seed: int = 20261207) -> list[Item]:
    items = []
    for c in _rows(CLAUSES):
        if c["channel"] not in CHANNELS or len(c["symptoms"]) + len(c["pulses"]) < 1:
            continue
        narrative = _mask(c["text_trad"], [*CHANNELS, *(x + "病" for x in CHANNELS)], "某經")
        opts = dict(zip("ABCDEF", CHANNELS, strict=True))
        answer = next(k for k, v in opts.items() if v == c["channel"])
        items.append(Item(
            item_id=f"shl-channel:{c['clause_no']:03d}", task="shl-channel",
            case=asdict(_case_from_clause(c, narrative)), options=opts, answer=answer,
            meta={"clause_no": c["clause_no"], "channel": c["channel"],
                  "source_id": c["source_id"], "license_id": c["license_id"]},
        ))
    return items


TASKS = {
    "shl-formula-mc": {"builder": build_formula_mc, "metric": "accuracy", "chance": 0.25,
                       "question": "根據以下《傷寒論》條文與四診信息，原文所用之方是哪一個？只回答選項字母。",
                       "contamination_risk": "high"},
    "shl-channel": {"builder": build_channel, "metric": "macro_f1", "chance": 1 / 6,
                    "question": "根據以下條文與四診信息，此證屬六經中的哪一經？只回答選項字母。",
                    "contamination_risk": "high"},
}


def freeze(task: str, out_dir: Path = OUT_DIR) -> tuple[Path, str]:
    """生成题库文件并返回 (路径, SHA-256)。"""
    items = TASKS[task]["builder"]()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{task}.jsonl"
    path.write_text("".join(json.dumps(asdict(i), ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def load(task: str, out_dir: Path = OUT_DIR) -> tuple[list[Item], str]:
    path = out_dir / f"{task}.jsonl"
    data = path.read_bytes()
    items = [Item(**json.loads(x)) for x in data.decode("utf-8").splitlines() if x.strip()]
    return items, hashlib.sha256(data).hexdigest()


def prompt(task: str, item: Item) -> str:
    case = CaseInput.from_dict(item.case)
    opts = "\n".join(f"{k}. {v}" for k, v in item.options.items())
    return f"{TASKS[task]['question']}\n\n{case.to_text()}\n\n選項：\n{opts}\n\n答案："

"""从 medicalcloud/shokanron（宋本《傷寒論》，按 1–398 条拆分）生成 TCM-AIRE 结构化数据。

用法：
    git clone --depth 1 https://github.com/medicalcloud/shokanron /tmp/shokanron
    pip install opencc
    python scripts/ingest_shanghanlun.py /tmp/shokanron

输出（data/classics/shanghanlun/）：
    clauses.jsonl          398 条：繁体原文、简体、篇章、六经、方证关系、症状、脉象
    formulas.jsonl         方剂：组成（原文剂量）、煎服法、出处条文
    herbs.jsonl            药物：出现次数、所在方剂
    MANIFEST.json          来源 commit、生成时间、统计数字、各文件 SHA-256

授权：古籍原文为公有领域；底本整理者新增的句读与元数据为 CC BY-SA 4.0，
因此本目录派生数据整体按 CC BY-SA 4.0 发布并署名（见 data/LEDGER.yaml）。
不收录底本的校异说明、日文/英文译文（仅取原文与公有领域部分）。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tcm_aire.knowledge.classic_parser import (  # noqa: E402
    extract_pulses,
    extract_tongue,
    match_lexicon,
    parse_clause,
)

OUT = ROOT / "data" / "classics" / "shanghanlun"
SOURCE_ID = "shanghanlun-song-zhao-kaimei"
LICENSE_ID = "CC-BY-SA-4.0"

CHAPTER_CHANNEL = {  # 篇目录号 -> 六经/篇类
    "08": "太陽", "09": "太陽", "10": "太陽", "11": "陽明", "12": "少陽",
    "13": "太陰", "14": "少陰", "15": "厥陰", "16": "霍亂", "17": "陰陽易差後勞復",
}
# 非症状用语：先占位，避免被单字词条误抽（如“厥陰”中的“厥”，“若吐若下”中的治法“吐”）
STOP_TERMS = ["四逆輩", "厥陰", "少陰", "太陰", "若吐", "吐下", "吐之", "可吐", "不可吐", "吐後", "發汗", "汗之", "下之", "可下", "吐若下"]


def load_converters():
    try:
        import opencc
    except ImportError:
        sys.exit("需要 opencc：pip install opencc")
    jp2t, t2s = opencc.OpenCC("jp2t.json"), opencc.OpenCC("t2s.json")
    return jp2t.convert, t2s.convert


def read_unit(path: Path) -> tuple[dict, str, list[str]]:
    """返回 (元数据, 原文, 底本漏录而由校注引录的方文列表)。"""
    raw = path.read_text(encoding="utf-8")
    _, fm, body = raw.split("---", 2)
    meta = yaml.safe_load(fm)
    original = body.split("## 原文", 1)[1].split("\n## ", 1)[0]
    supplements: list[str] = []
    notes = body.split("## 校異・校訂・注釈", 1)[1].split("\n## ", 1)[0] if "## 校異・校訂・注釈" in body else ""
    if "ベースにない" in notes:
        for q in re.findall(r"〔引用はじめ：Wikisource[^〕]*〕(.*?)〔引用おわり〕", notes, re.S):
            supplements.append(q.strip())
    return meta, original.strip(), supplements


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(src: str) -> int:
    src_root = Path(src).resolve()
    to_trad, to_simp = load_converters()
    lex = yaml.safe_load((ROOT / "config/lexicon/symptoms_shanghanlun.yaml").read_text(encoding="utf-8"))["terms"]
    lex_terms = [t["zh"] for t in lex]
    lex_simp = {t["zh"]: t["simp"] for t in lex}
    try:
        commit = subprocess.run(["git", "-C", str(src_root), "rev-parse", "HEAD"],
                                capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        commit = "unknown"

    check = yaml.safe_load((ROOT / "config/classics/shanghanlun_formulas.yaml").read_text(encoding="utf-8"))
    aliases: dict[str, str] = check["aliases"]
    herb_alias: dict[str, str] = check.get("herb_aliases", {})
    expected = [n for group in check["expected"].values() for n in group]

    # 第一遍：收集全书“××方”标题作为已知方名
    units = []
    for chap_dir in sorted(src_root.iterdir()):
        code = chap_dir.name[:2]
        if chap_dir.is_dir() and code in CHAPTER_CHANNEL:
            for f in sorted(chap_dir.glob("[0-9][0-9][0-9].md")):
                meta, original_jp, supp = read_unit(f)
                units.append((code, to_trad(chap_dir.name[3:]), f, meta, original_jp, to_trad(original_jp),
                              [to_trad(x) for x in supp]))
    known = set(expected) | set(aliases)
    for *_, trad, supp in units:
        for t in [trad, *supp]:
            known |= {b.name for b in parse_clause(t).formulas if b.name_method == "heading"}
    known = frozenset(known)

    clauses, formulas = [], {}
    herb_count: Counter[str] = Counter()
    herb_in: dict[str, set[str]] = defaultdict(set)
    unresolved = []

    for code, chapter_title, f, meta, original_jp, trad, supp in units:
        if True:
            n = int(meta["clause"])
            parsed = parse_clause(trad, known)
            supplemented = set()
            if not parsed.formulas:
                for t in supp:   # 底本漏录的方：取校注中引录的维基文库宋本文字
                    # 接在本条正文之后解析，引文无“××方”标题时可按条文推断方名
                    extra = [b for b in parse_clause(trad + "\n\n" + t, known).formulas if b.name_method != "unresolved"]
                    parsed.formulas += extra
                    supplemented |= {b.name for b in extra}

            scan = parsed.text
            for s in sorted(known, key=len, reverse=True) + STOP_TERMS:   # 先屏蔽方名（如“四逆湯”中的“四逆”）
                scan = scan.replace(s, "＿" * len(s))
            symptoms = match_lexicon(scan, lex_terms)
            pulses = extract_pulses(parsed.text)

            defined = []
            for b in parsed.formulas:
                if b.name_method == "unresolved":
                    unresolved.append(n)
                    continue
                name = aliases.get(b.name, b.name)
                defined.append(name)
                rec = formulas.setdefault(name, {
                    "formula_id": f"formula:{name}",
                    "name_trad": name, "name_simp": to_simp(name), "name_source": b.name,
                    "first_clause": n, "defined_in_clauses": [],
                    "herbs": [{"herb": herb_alias.get(h.herb, h.herb), "herb_simp": to_simp(herb_alias.get(h.herb, h.herb)),
                               "herb_source": h.herb, "amount_text": h.amount_text or None,
                               "processing": h.processing} for h in b.herbs],
                    "preparation_trad": b.preparation,
                    "name_method": b.name_method,
                    "supplemented_from": ("Wikisource《傷寒論（宋本）》，經底本校注引錄（底本漏錄）"
                                          if b.name in supplemented else None),
                    "source_id": SOURCE_ID, "license_id": LICENSE_ID,
                    "needs_review": True,
                })
                rec["defined_in_clauses"].append(n)
                if rec["first_clause"] == n:
                    for h in b.herbs:
                        herb_count[herb_alias.get(h.herb, h.herb)] += 1
                        herb_in[herb_alias.get(h.herb, h.herb)].add(name)

            clauses.append({
                "clause_id": f"shanghanlun:song:{n:03d}",
                "clause_no": n,
                "chapter": chapter_title,
                "channel": CHAPTER_CHANNEL[code],
                "text_trad": parsed.text,  # 已做异体字规范化
                "text_simp": to_simp(parsed.text),
                "text_original_jp": original_jp,
                "formulas_defined": defined,
                "formula_relations": [{"formula": aliases.get(m.name, m.name), "relation": m.relation}
                                      for m in parsed.mentions],
                "symptoms": [{"term": s, "simp": lex_simp[s]} for s in symptoms],
                "pulses": pulses,
                "pulses_simp": [to_simp(x) for x in pulses],
                "tongue": extract_tongue(parsed.text),
                "extraction": {"method": "rule+lexicon_v1.1", "needs_review": True},
                "source_unit": f.relative_to(src_root).as_posix(),
                "source_id": SOURCE_ID, "license_id": LICENSE_ID,
            })

    clauses.sort(key=lambda c: c["clause_no"])
    herbs = [{"herb_id": f"herb:{h}", "name_trad": h, "name_simp": to_simp(h), "formula_count": c,
              "formulas": sorted(herb_in[h]), "source_id": SOURCE_ID, "license_id": LICENSE_ID}
             for h, c in herb_count.most_common()]

    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "clauses.jsonl": clauses,
        "formulas.jsonl": sorted(formulas.values(), key=lambda r: r["first_clause"]),
        "herbs.jsonl": herbs,
    }
    for name, rows in files.items():
        with (OUT / name).open("w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    manifest = {
        "dataset": "傷寒論（宋本·趙開美翻刻本系統）結構化數據 V1.1",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": {"repo": "https://github.com/medicalcloud/shokanron", "commit": commit,
                   "attribution": "傷寒論（宋本）原文・注・現代語訳（Hideaki Takata） https://github.com/medicalcloud/shokanron"},
        "license": "CC BY-SA 4.0（派生數據）；古籍原文為公有領域",
        "conversion": "OpenCC jp2t（日本新字體→繁體）、t2s（繁體→簡體）",
        "counts": {"clauses": len(clauses), "formulas": len(formulas), "herbs": len(herbs),
                   "clauses_with_symptoms": sum(1 for c in clauses if c["symptoms"]),
                   "clauses_with_tongue": [c["clause_no"] for c in clauses if c["tongue"]],
                   "unresolved_formula_blocks": unresolved},
        "checklist": {
            "expected": len(expected),
            "missing": [n for n in expected if n not in formulas and n not in check["no_composition"]],
            "not_in_checklist": [n for n in formulas if n not in expected],
        },
        "notes": [
            "全部自動抽取，needs_review=true，須經中醫專家複核後方可用於模型訓練評估。",
            "劑量僅保留原文，不做現代克數折算；amount_text 為 null 表示原文未載劑量（如柴胡桂枝湯之桂枝）。",
            "症狀含或然症（“或……”）在內，未區分主症與或然症。",
            "113 方含重出的麻黃杏子甘草石膏湯（第162條）與蜜煎導；禹餘糧丸宋本原缺組成，未計入。",
            "方名以宋本為準；個別方名異寫（如“梔子甘草湯豉”）保留底本原樣，待校勘。",
        ],
        "sha256": {name: sha256(OUT / name) for name in files},
    }
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({**manifest["counts"], **manifest["checklist"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))

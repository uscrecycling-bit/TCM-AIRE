"""收录张仲景著作及相关经典（medicalcloud 系列底本），输出到 data/classics/<book>/。

用法：
    python scripts/ingest_classics.py jinkui  /path/to/kinkiyoryaku     # 金匱要略
    python scripts/ingest_classics.py bencao  /path/to/shinnohonzokyo   # 神農本草經
    python scripts/ingest_classics.py nanjing /path/to/nangyo           # 難經

《伤寒论》仍用 scripts/ingest_shanghanlun.py（其输出与评测题库哈希绑定，保持不变）。
授权：古籍原文公有领域；底本句读与元数据 CC BY-SA 4.0 → 派生数据按 CC BY-SA 4.0 发布并署名。
所有自动抽取结果 needs_review=true。
"""

from __future__ import annotations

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
sys.path.insert(0, str(ROOT / "scripts"))

from ingest_shanghanlun import STOP_TERMS, load_converters, read_unit, sha256  # noqa: E402

from tcm_aire.knowledge.classic_parser import (  # noqa: E402
    CHAR_NORMALIZE,
    extract_pulses,
    extract_tongue,
    match_lexicon,
    parse_clause,
)

LICENSE_ID = "CC-BY-SA-4.0"
# 附方前的出处书名：“千金翼炙甘草湯” → 出处“千金翼”，方名“炙甘草湯”
ATTRIBUTED_SOURCES = ("千金翼", "千金", "外臺", "外台", "肘後", "近效方", "古今錄驗", "崔氏", "深師", "范汪", "張仲景", "仲景")

BOOKS = {
    "jinkui": {
        "title": "金匱要略（新編金匱要略方論·四部叢刊本）",
        "source_id": "jinkui-sbck",
        "repo": "https://github.com/medicalcloud/kinkiyoryaku",
        "attribution": "金匱要略（新編金匱要略方論）原文・注・現代語訳（Hideaki Takata） https://github.com/medicalcloud/kinkiyoryaku",
        "chapters": range(1, 26),
    },
    "bencao": {
        "title": "神農本草經（孫星衍、孫馮翼 輯本）",
        "source_id": "bencao-sun-xingyan",
        "repo": "https://github.com/medicalcloud/shinnohonzokyo",
        "attribution": "神農本草経（孫星衍輯本）原文・注・現代語訳（Hideaki Takata） https://github.com/medicalcloud/shinnohonzokyo",
        "chapters": range(1, 4),
    },
    "nanjing": {
        "title": "難經（王翰林集註·四部叢刊本）",
        "source_id": "nanjing-wang-hanlin-jizhu",
        "repo": "https://github.com/medicalcloud/nangyo",
        "attribution": "難経（王翰林集註）原文・注・現代語訳（Hideaki Takata） https://github.com/medicalcloud/nangyo",
        "chapters": range(1, 14),
    },
}


def _commit(src: Path) -> str:
    try:
        return subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def _units(src: Path, chapters) -> list[tuple[int, str, Path]]:
    out = []
    for d in sorted(src.iterdir()):
        m = re.match(r"^(\d\d)_(.+)$", d.name)
        if d.is_dir() and m and int(m.group(1)) in chapters:
            for f in sorted(d.glob("[0-9][0-9][0-9].md")):
                out.append((int(m.group(1)), m.group(2), f))
    return out


def _write(out: Path, files: dict[str, list[dict]], manifest: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in files.items():
        with (out / name).open("w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    manifest["sha256"] = {name: sha256(out / name) for name in files}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _manifest(book: str, src: Path, counts: dict, notes: list[str]) -> dict:
    b = BOOKS[book]
    return {
        "dataset": f"{b['title']} 結構化數據",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": {"repo": b["repo"], "commit": _commit(src), "attribution": b["attribution"]},
        "license": "CC BY-SA 4.0（派生數據）；古籍原文為公有領域",
        "conversion": "OpenCC jp2t（日本新字體→繁體）、t2s（繁體→簡體）",
        "counts": counts,
        "notes": notes,
    }


# ---------------- 金匱要略 ----------------

def ingest_jinkui(src: Path) -> dict:
    b = BOOKS["jinkui"]
    to_trad, to_simp = load_converters()
    lex = yaml.safe_load((ROOT / "config/lexicon/symptoms_shanghanlun.yaml").read_text(encoding="utf-8"))["terms"]
    lex_terms, lex_simp = [t["zh"] for t in lex], {t["zh"]: t["simp"] for t in lex}
    shl = [json.loads(x)["name_trad"] for x in
           (ROOT / "data/classics/shanghanlun/formulas.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]

    units = []
    for chap, title, f in _units(src, b["chapters"]):
        meta, original_jp, supp = read_unit(f)
        units.append((chap, to_trad(title).translate(CHAR_NORMALIZE), f, meta, to_trad(original_jp)))

    known = set(shl)
    for *_, trad in units:
        known |= {x.name for x in parse_clause(trad, annotated_headings=True).formulas if x.name_method == "heading"}
    known = frozenset(known)

    clauses, formulas = [], {}
    herb_count: Counter[str] = Counter()
    herb_in: dict[str, set[str]] = defaultdict(set)
    unresolved = []
    for seq, (chap, title, f, _meta, trad) in enumerate(units, 1):
        unit_no = int(f.stem)
        cid = f"jinkui:sbck:{chap:02d}-{unit_no:03d}"
        parsed = parse_clause(trad, known, annotated_headings=True)
        scan = parsed.text
        for s in sorted(known, key=len, reverse=True) + STOP_TERMS:
            scan = scan.replace(s, "＿" * len(s))
        defined = []
        for blk in parsed.formulas:
            if blk.name_method == "unresolved":
                unresolved.append(cid)
                continue
            name, attributed = blk.name, None
            name = re.sub(r"^方", "", re.sub(r"方$", "", name)) if len(name) > 3 else name
            if name in ("此湯", "此方", "其方"):
                unresolved.append(cid)
                continue
            kind = "formula" if re.search(r"(湯|散|丸|煎|酒|膏|飲子|導)$", name) else "remedy"
            for prefix in ATTRIBUTED_SOURCES:
                if name.startswith(prefix) and len(name) > len(prefix) + 1:
                    attributed, name = prefix, name[len(prefix):]
                    break
            name = re.sub(r"^方", "", name) if len(name) > 3 else name     # “千金方越婢加朮湯”
            defined.append(name)
            rec = formulas.setdefault(name, {
                "formula_id": f"{kind}:{name}", "kind": kind, "name_trad": name, "name_simp": to_simp(name),
                "name_source": blk.name, "attributed_source": attributed,
                "first_clause": cid, "chapter": title, "defined_in_clauses": [],
                "herbs": [{"herb": h.herb, "herb_simp": to_simp(h.herb), "herb_source": h.herb,
                           "amount_text": h.amount_text or None, "processing": h.processing} for h in blk.herbs],
                "preparation_trad": blk.preparation, "indication_trad": blk.indication or None,
                "name_method": blk.name_method, "also_in_shanghanlun": name in shl,
                "source_id": b["source_id"], "license_id": LICENSE_ID, "needs_review": True,
            })
            rec["defined_in_clauses"].append(cid)
            if rec["first_clause"] == cid:
                for h in blk.herbs:
                    herb_count[h.herb] += 1
                    herb_in[h.herb].add(name)
        clauses.append({
            "clause_id": cid, "clause_seq": seq, "chapter_no": chap, "unit_no": unit_no, "chapter": title,
            "channel": None, "disease_chapter": re.sub(r"第[一二三四五六七八九十]+$", "", title),
            "text_trad": parsed.text, "text_simp": to_simp(parsed.text),
            "formulas_defined": defined,
            "formula_relations": [{"formula": m.name, "relation": m.relation} for m in parsed.mentions],
            "symptoms": [{"term": s, "simp": lex_simp[s]} for s in match_lexicon(scan, lex_terms)],
            "pulses": extract_pulses(parsed.text),
            "pulses_simp": [to_simp(x) for x in extract_pulses(parsed.text)],
            "tongue": extract_tongue(parsed.text),
            "extraction": {"method": "rule+lexicon_v1.1", "needs_review": True},
            "source_unit": f.relative_to(src).as_posix(), "source_id": b["source_id"], "license_id": LICENSE_ID,
        })
    herbs = [{"herb_id": f"herb:{h}", "name_trad": h, "name_simp": to_simp(h), "formula_count": c,
              "formulas": sorted(herb_in[h]), "source_id": b["source_id"], "license_id": LICENSE_ID}
             for h, c in herb_count.most_common()]
    counts = {"chapters": len({c["chapter_no"] for c in clauses}), "clauses": len(clauses),
              "formulas": len(formulas), "herbs": len(herbs),
              "formulas_shared_with_shanghanlun": sum(1 for f in formulas.values() if f["also_in_shanghanlun"]),
              "fufang_with_attributed_source": sum(1 for f in formulas.values() if f["attributed_source"]),
              "remedies_descriptive_title": sum(1 for f in formulas.values() if f["kind"] == "remedy"),
              "clauses_with_tongue": len([c for c in clauses if c["tongue"]]),
              "unresolved_formula_blocks": unresolved}
    notes = ["全部自動抽取，needs_review=true。",
             "劑量僅保留原文，不做現代克數折算；amount_text 為 null 表示原文未載。",
             "條號為篇內條號（clause_id 含篇號），clause_seq 為全書順序號。",
             "症狀詞表沿用《傷寒論》詞表，《金匱》雜病症狀覆蓋不全，待擴充。",
             "第 23–25 篇（雜療方、禽獸魚蟲禁忌、果實菜穀禁忌）一併收錄；以描述性標題命名的療法記為 kind=remedy。",
             "藥名保留底本寫法（如 黃耆/黃茋、防己/防巳）；規範化見 config/classics/herb_aliases.yaml。"]
    _write(ROOT / "data/classics/jinkui", {"clauses.jsonl": clauses,
                                           "formulas.jsonl": sorted(formulas.values(), key=lambda r: r["first_clause"]),
                                           "herbs.jsonl": herbs}, _manifest("jinkui", src, counts, notes))
    return counts


# ---------------- 神農本草經 ----------------

GRADES = {1: "上品", 2: "中品", 3: "下品"}


def _strip_notes(s: str) -> str:
    return re.sub(r"（[^）]*）", "", s)


def ingest_bencao(src: Path) -> dict:
    b = BOOKS["bencao"]
    to_trad, to_simp = load_converters()
    rows, unparsed = [], []
    for chap, _title, f in _units(src, b["chapters"]):
        meta, original_jp, _ = read_unit(f)
        if meta.get("kind") != "drug":
            continue
        trad = to_trad(original_jp).translate(CHAR_NORMALIZE)
        paras = [p.strip() for p in trad.split("\n\n") if p.strip()]
        name = to_trad(str(meta["name"])).translate(CHAR_NORMALIZE)
        body = next((p for p in paras if not p.startswith("**") and (p.startswith("味") or "味" in p[:6])), "")
        main = _strip_notes(body)
        m = re.match(r"^味([^、。，]+)[、，]\s*((?:大|微)?[寒熱溫涼]|平)(?:[、，]\s*(有毒|無毒))?[、。，]?", main)
        if not m:   # “味苦寒。”“味辛。”（无逗号或只记味）
            m = re.match(r"^味([酸苦甘辛鹹]+)((?:大|微)?[寒熱溫涼]|平)?[、。，]", main)
        if not m:
            unparsed.append(name)
        tastes = re.findall(r"[酸苦甘辛鹹]", m.group(1)) if m else []
        nature = m.group(2) if m else None
        rest = main[m.end():].lstrip("、。，") if m else main
        aliases = re.findall(r"一名([^、。]+)", rest)
        habitat = (re.findall(r"生([^、。]*?(?:山谷|川谷|川澤|平澤|池澤|平谷|山|谷|澤|水|田野|土中|海))", rest) or [None])[0]
        indications = re.split(r"一名|生[^、。]*?(?:山谷|川谷|川澤|平澤|池澤|平谷)", rest)[0].strip("、。 ")
        rows.append({
            "bencao_id": f"bencao:{chap}-{f.stem}", "herb_id": f"herb:{name}",
            "name_trad": name, "name_simp": to_simp(name), "grade": GRADES[chap],
            "tastes": tastes, "nature": nature,
            "toxicity_note": "有毒" if "有毒" in main else None,
            "indications_trad": indications, "indications_simp": to_simp(indications),
            "aliases": aliases, "habitat": habitat,
            "long_term_use_claim": "久服" in main,       # 本經“久服輕身延年”類記載：歷史文獻，不作現代用藥依據
            "text_trad": main, "source_unit": f.relative_to(src).as_posix(),
            "source_id": b["source_id"], "license_id": LICENSE_ID, "needs_review": True,
        })
    counts = {"drugs": len(rows), **{g: sum(1 for r in rows if r["grade"] == g) for g in GRADES.values()},
              "unparsed_taste_nature": unparsed}
    notes = ["孫星衍輯本正文；行間考證（括注）已從 text_trad 中去除。",
             "“久服輕身”“不老神仙”等為歷史文獻記載，不構成現代用藥或保健依據（long_term_use_claim 標記）。",
             "本經多數藥物未載毒性；有毒與否須以現代藥典與毒理資料為準（見 M6 安全模塊）。"]
    _write(ROOT / "data/classics/bencao", {"drugs.jsonl": rows}, _manifest("bencao", src, counts, notes))
    return counts


# ---------------- 難經 ----------------

def ingest_nanjing(src: Path) -> dict:
    b = BOOKS["nanjing"]
    to_trad, to_simp = load_converters()
    rows = []
    for _chap, title, f in _units(src, b["chapters"]):
        meta, original_jp, _ = read_unit(f)
        trad = to_trad(original_jp).translate(CHAR_NORMALIZE).replace("�", "")
        text = re.sub(r"\n{2,}", "\n", trad).strip()
        n = int(meta.get("clause", int(f.stem)))
        rows.append({
            "clause_id": f"nanjing:{n:02d}", "clause_no": n, "chapter": to_trad(title).translate(CHAR_NORMALIZE),
            "text_trad": text, "text_simp": to_simp(text), "pulses": extract_pulses(text),
            "source_unit": f.relative_to(src).as_posix(), "source_id": b["source_id"], "license_id": LICENSE_ID,
        })
    rows.sort(key=lambda r: r["clause_no"])
    counts = {"clauses": len(rows), "chapters": len({r["chapter"] for r in rows})}
    _write(ROOT / "data/classics/nanjing", {"clauses.jsonl": rows},
           _manifest("nanjing", src, counts, ["只收《難經》正文，不收集註注文。"]))
    return counts


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in BOOKS:
        sys.exit(__doc__)
    fn = {"jinkui": ingest_jinkui, "bencao": ingest_bencao, "nanjing": ingest_nanjing}[argv[1]]
    print(json.dumps(fn(Path(argv[2]).resolve()), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

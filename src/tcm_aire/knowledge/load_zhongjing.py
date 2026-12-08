"""载入仲景全书（伤寒论 + 金匮要略）、神农本草经、难经，并做药名规范化。

用法：python -m tcm_aire.knowledge.load_zhongjing [数据库路径，默认 database/knowledge.sqlite]

《伤寒论》仍由 load_classics.load 载入（每日快照与测试依赖其计数）。本模块在其后追加其余各书。
方剂中的药物统一映射到规范药名（herb:<规范名>），原写法保留在 dose_text 前缀与 herb_alias 表。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ..governance.registry import connect
from . import load_classics
from .store import require_provenance

ROOT = Path(__file__).resolve().parents[3]
CLASSICS = ROOT / "data" / "classics"
ALIASES = ROOT / "config" / "classics" / "herb_aliases.yaml"

SOURCES = {
    "jinkui": ("jinkui-sbck", "金匱要略（新編金匱要略方論·四部叢刊本）", "張仲景 著；王叔和 編次；林億 等 校",
               "https://github.com/medicalcloud/kinkiyoryaku"),
    "bencao": ("bencao-sun-xingyan", "神農本草經（孫星衍、孫馮翼 輯本）", "孫星衍、孫馮翼 輯",
               "https://github.com/medicalcloud/shinnohonzokyo"),
    "nanjing": ("nanjing-wang-hanlin-jizhu", "難經（王翰林集註·四部叢刊本）", "秦越人（託名）；王惟一 等 集註",
                "https://github.com/medicalcloud/nangyo"),
}
BOOK_NAMES = {"jinkui": "金匱要略", "nanjing": "難經"}
EDITIONS = {"jinkui": "四部叢刊本", "nanjing": "王翰林集註·四部叢刊本"}


def _rows(book: str, name: str) -> list[dict]:
    p = CLASSICS / book / name
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def alias_map(path: Path = ALIASES) -> dict[str, dict]:
    """raw 写法 → {canonical, bencao, certainty, note}"""
    out: dict[str, dict] = {}
    for canon, v in yaml.safe_load(path.read_text(encoding="utf-8"))["herbs"].items():
        for raw in [canon, *v.get("raw", [])]:
            out[raw] = {"canonical": canon, "bencao": v.get("bencao"), "certainty": v["certainty"],
                        "note": v.get("note")}
    return out


def canonical(name: str, amap: dict[str, dict]) -> str:
    return amap.get(name, {}).get("canonical", name)


def _source(con: sqlite3.Connection, book: str) -> str:
    sid, title, author, url = SOURCES[book]
    con.execute(
        "INSERT OR IGNORE INTO source(source_id,title,source_type,author,edition,year,identifier,license_id,created_at) "
        "VALUES (?,?,?,?,?,NULL,?,?,?)",
        (sid, title, "classic", author, EDITIONS.get(book, "孫星衍輯本"), url, "CC-BY-SA-4.0",
         datetime.now(UTC).isoformat(timespec="seconds")),
    )
    require_provenance(con, sid, "CC-BY-SA-4.0")
    return sid


def _herb(con: sqlite3.Connection, name: str, simp: str, sid: str) -> str:
    hid = f"herb:{name}"
    con.execute("INSERT OR IGNORE INTO term(term_id,name_zh,name_zh_simp,category,source_id,license_id) "
                "VALUES (?,?,?,?,?,?)", (hid, name, simp, "herb", sid, "CC-BY-SA-4.0"))
    con.execute("INSERT OR IGNORE INTO herb(herb_id) VALUES (?)", (hid,))
    return hid


def load_all(con: sqlite3.Connection) -> dict[str, int]:
    load_classics.load(con)                                  # 伤寒论（含 license 表）
    amap = alias_map()
    with con:
        # ---- 金匮要略 ----
        sid = _source(con, "jinkui")
        for f in _rows("jinkui", "formulas.jsonl"):
            fid = f["formula_id"]
            con.execute("INSERT OR IGNORE INTO term(term_id,name_zh,name_zh_simp,category,source_id,license_id) "
                        "VALUES (?,?,?,?,?,?)", (fid, f["name_trad"], f["name_simp"], "formula", sid, "CC-BY-SA-4.0"))
            con.execute("INSERT OR IGNORE INTO formula(formula_id, origin_source_id) VALUES (?,?)", (fid, sid))
            for h in f["herbs"]:
                canon = canonical(h["herb"], amap)
                hid = _herb(con, canon, canon if canon != h["herb"] else h["herb_simp"], sid)
                dose = (h["amount_text"] or "") + (f"（{h['processing']}）" if h["processing"] else "")
                raw = f"[{h['herb']}]" if canon != h["herb"] else ""
                con.execute("INSERT OR IGNORE INTO formula_herb(formula_id,herb_id,role,dose_text,dose_g_modern,source_id) "
                            "VALUES (?,?,NULL,?,NULL,?)", (fid, hid, (raw + dose) or None, sid))
        for c in _rows("jinkui", "clauses.jsonl"):
            con.execute("INSERT OR REPLACE INTO classic_clause VALUES (?,?,?,?,?,?,?,?,1,?,?)",
                        (c["clause_id"], "金匱要略", EDITIONS["jinkui"], c["clause_seq"], c["chapter"], None,
                         c["text_trad"], c["text_simp"], sid, "CC-BY-SA-4.0"))
            for seq, rel in enumerate(c["formula_relations"]):
                fid = f"formula:{rel['formula']}"
                if con.execute("SELECT 1 FROM formula WHERE formula_id=?", (fid,)).fetchone():
                    con.execute("INSERT OR IGNORE INTO clause_formula VALUES (?,?,?,?)",
                                (c["clause_id"], fid, rel["relation"], seq))
            for s in c["symptoms"]:
                tid = f"symptom:{s['term']}"
                if con.execute("SELECT 1 FROM term WHERE term_id=?", (tid,)).fetchone():
                    con.execute("INSERT OR IGNORE INTO clause_finding VALUES (?,?,?,?,1)",
                                (c["clause_id"], tid, "symptom", c["extraction"]["method"]))
            for p in c["pulses"]:
                tid = f"pulse:{p}"
                con.execute("INSERT OR IGNORE INTO term(term_id,name_zh,name_zh_simp,category,source_id,license_id) "
                            "VALUES (?,?,?,?,?,?)", (tid, f"脈{p}", f"脉{p}", "pulse", sid, "CC-BY-SA-4.0"))
                con.execute("INSERT OR IGNORE INTO clause_finding VALUES (?,?,?,?,1)",
                            (c["clause_id"], tid, "pulse", c["extraction"]["method"]))
            for t in c["tongue"]:
                for feat in t["features"]:
                    tid = f"tongue:{feat}"
                    con.execute("INSERT OR IGNORE INTO term(term_id,name_zh,name_zh_simp,category,source_id,license_id) "
                                "VALUES (?,?,?,?,?,?)", (tid, feat, feat, "tongue", sid, "CC-BY-SA-4.0"))
                    con.execute("INSERT OR IGNORE INTO clause_finding VALUES (?,?,?,?,1)",
                                (c["clause_id"], tid, "tongue", c["extraction"]["method"]))

        # ---- 难经 ----
        sid = _source(con, "nanjing")
        for c in _rows("nanjing", "clauses.jsonl"):
            con.execute("INSERT OR REPLACE INTO classic_clause VALUES (?,?,?,?,?,?,?,?,1,?,?)",
                        (c["clause_id"], "難經", EDITIONS["nanjing"], c["clause_no"], c["chapter"], None,
                         c["text_trad"], c["text_simp"], sid, "CC-BY-SA-4.0"))

        # ---- 神农本草经 ----
        sid = _source(con, "bencao")
        by_name: dict[str, str] = {}
        for d in _rows("bencao", "drugs.jsonl"):
            con.execute("INSERT OR REPLACE INTO bencao_drug VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (d["bencao_id"], d["name_trad"], d["name_simp"], d["grade"],
                         json.dumps(d["tastes"], ensure_ascii=False), d["nature"], d["toxicity_note"],
                         d["indications_trad"], d["indications_simp"], json.dumps(d["aliases"], ensure_ascii=False),
                         d["habitat"], int(d["long_term_use_claim"]), sid, "CC-BY-SA-4.0"))
            by_name[d["name_trad"]] = d["bencao_id"]

        # ---- 药名规范化与本经对照 ----
        herb_ids = [r[0] for r in con.execute("SELECT herb_id FROM herb")]
        for raw, a in amap.items():
            hid = f"herb:{a['canonical']}"
            if hid in herb_ids:
                con.execute("INSERT OR IGNORE INTO herb_alias VALUES (?,?,?,?,?)",
                            (raw, hid, a["bencao"], a["certainty"], a["note"]))
        for hid in herb_ids:
            name = hid.split(":", 1)[1]
            a = amap.get(name)
            bname = a["bencao"] if a else name
            cert = a["certainty"] if a else "high"
            if bname and bname in by_name:
                bid = by_name[bname]
                con.execute("INSERT OR IGNORE INTO herb_bencao VALUES (?,?,?)", (hid, bid, cert))
                tastes, nature = con.execute("SELECT tastes, nature FROM bencao_drug WHERE bencao_id=?",
                                             (bid,)).fetchone()
                con.execute("UPDATE herb SET flavor=COALESCE(flavor, ?), nature=COALESCE(nature, ?) WHERE herb_id=?",
                            ("、".join(json.loads(tastes)) or None, nature, hid))

    def n(sql: str) -> int:
        return con.execute(sql).fetchone()[0]

    return {
        "clauses_shanghanlun": n("SELECT COUNT(*) FROM classic_clause WHERE book='傷寒論'"),
        "clauses_jinkui": n("SELECT COUNT(*) FROM classic_clause WHERE book='金匱要略'"),
        "clauses_nanjing": n("SELECT COUNT(*) FROM classic_clause WHERE book='難經'"),
        "formulas": n("SELECT COUNT(*) FROM formula"),
        "herbs": n("SELECT COUNT(*) FROM herb"),
        "bencao_drugs": n("SELECT COUNT(*) FROM bencao_drug"),
        "herbs_linked_to_bencao": n("SELECT COUNT(DISTINCT herb_id) FROM herb_bencao"),
        "formula_herb": n("SELECT COUNT(*) FROM formula_herb"),
        "clause_formula": n("SELECT COUNT(*) FROM clause_formula"),
    }


def main(argv: list[str]) -> int:
    db = Path(argv[1]) if len(argv) > 1 else ROOT / "database" / "knowledge.sqlite"
    con = connect(db)
    print(json.dumps(load_all(con), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""把 data/classics/shanghanlun/*.jsonl 载入 SQLite 知识库。

用法：python -m tcm_aire.knowledge.load_classics [数据库路径，默认 database/knowledge.sqlite]
全部写入都经过出处/授权检查（store.require_provenance）。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ..governance.registry import connect
from .store import require_provenance

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data" / "classics" / "shanghanlun"
LEXICON = ROOT / "config" / "lexicon" / "symptoms_shanghanlun.yaml"
PULSE_SIMP = {"緊": "紧", "緩": "缓", "數": "数", "遲": "迟", "澀": "涩", "濇": "涩", "細": "细", "實": "实",
              "虛": "虚", "結": "结", "長": "长", "動": "动", "洪大": "洪大"}

SOURCE = {
    "source_id": "shanghanlun-song-zhao-kaimei",
    "title": "傷寒論（宋本·趙開美翻刻本系統）；數字底本：傷寒論（宋本）原文・注・現代語訳（Hideaki Takata）",
    "source_type": "classic",
    "author": "張仲景 著；王叔和 編次；林億 等 校",
    "edition": "宋本（明·趙開美翻刻）",
    "year": None,
    "identifier": "https://github.com/medicalcloud/shokanron",
    "license_id": "CC-BY-SA-4.0",
}
LICENSES = [
    ("CC-BY-SA-4.0", "Creative Commons Attribution-ShareAlike 4.0", "https://creativecommons.org/licenses/by-sa/4.0/", 1,
     "古籍原文為公有領域；底本整理者新增的句讀與元數據為 CC BY-SA 4.0"),
    ("public-domain", "Public Domain", None, 1, None),
]


def _rows(name: str) -> list[dict]:
    with (DATA / name).open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _term(con: sqlite3.Connection, term_id: str, zh: str, simp: str, category: str) -> None:
    con.execute(
        "INSERT OR IGNORE INTO term(term_id,name_zh,name_zh_simp,category,source_id,license_id) VALUES (?,?,?,?,?,?)",
        (term_id, zh, simp, category, SOURCE["source_id"], SOURCE["license_id"]),
    )


def load(con: sqlite3.Connection) -> dict[str, int]:
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with con:
        con.executemany("INSERT OR IGNORE INTO license VALUES (?,?,?,?,?)", LICENSES)
        con.execute(
            "INSERT OR IGNORE INTO source(source_id,title,source_type,author,edition,year,identifier,license_id,created_at) "
            "VALUES (:source_id,:title,:source_type,:author,:edition,:year,:identifier,:license_id,:created_at)",
            {**SOURCE, "created_at": now},
        )
        require_provenance(con, SOURCE["source_id"], SOURCE["license_id"])

        lex = {t["zh"]: t for t in yaml.safe_load(LEXICON.read_text(encoding="utf-8"))["terms"]}

        for h in _rows("herbs.jsonl"):
            _term(con, h["herb_id"], h["name_trad"], h["name_simp"], "herb")
            con.execute("INSERT OR IGNORE INTO herb(herb_id) VALUES (?)", (h["herb_id"],))

        for f in _rows("formulas.jsonl"):
            _term(con, f["formula_id"], f["name_trad"], f["name_simp"], "formula")
            con.execute("INSERT OR IGNORE INTO formula(formula_id, origin_source_id) VALUES (?,?)",
                        (f["formula_id"], SOURCE["source_id"]))
            for h in f["herbs"]:
                hid = f"herb:{h['herb']}"
                _term(con, hid, h["herb"], h["herb_simp"], "herb")
                con.execute("INSERT OR IGNORE INTO herb(herb_id) VALUES (?)", (hid,))
                dose = (h["amount_text"] or "") + (f"（{h['processing']}）" if h["processing"] else "")
                con.execute(
                    "INSERT OR IGNORE INTO formula_herb(formula_id,herb_id,role,dose_text,dose_g_modern,source_id) "
                    "VALUES (?,?,NULL,?,NULL,?)",
                    (f["formula_id"], hid, dose or None, SOURCE["source_id"]),
                )

        for c in _rows("clauses.jsonl"):
            con.execute(
                "INSERT OR REPLACE INTO classic_clause VALUES (?,?,?,?,?,?,?,?,1,?,?)",
                (c["clause_id"], "傷寒論", "宋本（趙開美翻刻本系統）", c["clause_no"], c["chapter"], c["channel"],
                 c["text_trad"], c["text_simp"], SOURCE["source_id"], SOURCE["license_id"]),
            )
            for seq, rel in enumerate(c["formula_relations"]):
                fid = f"formula:{rel['formula']}"
                if con.execute("SELECT 1 FROM formula WHERE formula_id=?", (fid,)).fetchone():
                    con.execute("INSERT OR IGNORE INTO clause_formula VALUES (?,?,?,?)",
                                (c["clause_id"], fid, rel["relation"], seq))
            for s in c["symptoms"]:
                tid = f"symptom:{s['term']}"
                _term(con, tid, s["term"], s["simp"], "symptom")
                meta = lex.get(s["term"], {})
                con.execute("INSERT OR IGNORE INTO symptom(symptom_id,diagnostic_method,is_red_flag) VALUES (?,?,?)",
                            (tid, meta.get("method", "问"), int(bool(meta.get("red_flag")))))
                con.execute("INSERT OR IGNORE INTO clause_finding VALUES (?,?,?,?,1)",
                            (c["clause_id"], tid, "symptom", c["extraction"]["method"]))
            for p in c["pulses"]:
                tid = f"pulse:{p}"
                _term(con, tid, f"脈{p}", "脉" + PULSE_SIMP.get(p, p), "pulse")
                con.execute("INSERT OR IGNORE INTO clause_finding VALUES (?,?,?,?,1)",
                            (c["clause_id"], tid, "pulse", c["extraction"]["method"]))

        for c in _rows("clauses.jsonl"):
            for t in c.get("tongue", []):
                for feat in t["features"]:
                    tid = f"tongue:{feat}"
                    _term(con, tid, feat, feat, "tongue")
                    con.execute("INSERT OR IGNORE INTO clause_finding VALUES (?,?,?,?,1)",
                                (c["clause_id"], tid, "tongue", c["extraction"]["method"]))

    def n(sql: str) -> int:
        return con.execute(sql).fetchone()[0]

    return {
        "clauses": n("SELECT COUNT(*) FROM classic_clause"),
        "formulas": n("SELECT COUNT(*) FROM formula"),
        "herbs": n("SELECT COUNT(*) FROM herb"),
        "formula_herb": n("SELECT COUNT(*) FROM formula_herb"),
        "clause_formula": n("SELECT COUNT(*) FROM clause_formula"),
        "clause_finding": n("SELECT COUNT(*) FROM clause_finding"),
    }


def main(argv: list[str]) -> int:
    db = Path(argv[1]) if len(argv) > 1 else ROOT / "database" / "knowledge.sqlite"
    con = connect(db)
    print(json.dumps(load(con), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

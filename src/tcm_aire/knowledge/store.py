"""M1 中医知识数据库访问层。入库强制检查出处与授权。"""

from __future__ import annotations

import sqlite3


class LicenseError(ValueError):
    pass


def require_provenance(con: sqlite3.Connection, source_id: str, license_id: str) -> None:
    if not con.execute("SELECT 1 FROM license WHERE license_id=?", (license_id,)).fetchone():
        raise LicenseError(f"unknown license: {license_id}")
    row = con.execute("SELECT license_id FROM source WHERE source_id=?", (source_id,)).fetchone()
    if not row:
        raise LicenseError(f"unknown source: {source_id}")


def add_term(con: sqlite3.Connection, term_id: str, name_zh: str, category: str,
             source_id: str, license_id: str, **extra: str | None) -> None:
    require_provenance(con, source_id, license_id)
    con.execute(
        "INSERT INTO term(term_id,name_zh,name_en,category,definition,school,source_id,license_id) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (term_id, name_zh, extra.get("name_en"), category, extra.get("definition"),
         extra.get("school"), source_id, license_id),
    )


def syndrome_weights(con: sqlite3.Connection) -> dict[str, dict[str, float]]:
    """为 M3 加载证候-症状权重（多出处取平均）。"""
    out: dict[str, dict[str, float]] = {}
    for syn, sym, w in con.execute(
        "SELECT syndrome_id, symptom_id, AVG(weight) FROM syndrome_symptom GROUP BY syndrome_id, symptom_id"
    ):
        out.setdefault(syn, {})[sym] = w
    return out

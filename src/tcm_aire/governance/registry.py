"""模型注册表：晋级、回滚、审计（哈希链）。基于 SQLite。"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .release_gate import TransitionRequest, check_transition

SCHEMA_DIR = Path(__file__).resolve().parents[3] / "database" / "schema"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: str | Path = ":memory:", schema_dir: Path = SCHEMA_DIR) -> sqlite3.Connection:
    """打开数据库，并按文件名顺序应用尚未执行的迁移（database/schema/NNN_*.sql）。"""
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("CREATE TABLE IF NOT EXISTS schema_migration (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    done = {r[0] for r in con.execute("SELECT name FROM schema_migration")}
    if not done and con.execute("SELECT 1 FROM sqlite_master WHERE name='model_registry'").fetchone():
        done = {"001_core.sql"}  # V1.0 创建、尚无迁移记录的旧库
        con.execute("INSERT INTO schema_migration VALUES (?, ?)", ("001_core.sql", _now()))
    for f in sorted(schema_dir.glob("[0-9][0-9][0-9]_*.sql")):
        if f.name not in done:
            con.executescript(f.read_text(encoding="utf-8"))
            con.execute("INSERT INTO schema_migration VALUES (?, ?)", (f.name, _now()))
    con.commit()
    return con


def audit(con: sqlite3.Connection, actor: str, actor_type: str, action: str, target: str, detail: dict) -> str:
    row = con.execute("SELECT entry_hash FROM audit_log ORDER BY audit_id DESC LIMIT 1").fetchone()
    prev = row[0] if row else ""
    ts = _now()
    payload = json.dumps([prev, actor, actor_type, action, target, detail, ts], ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256(payload.encode()).hexdigest()
    con.execute(
        "INSERT INTO audit_log(actor,actor_type,action,target,detail,prev_hash,entry_hash,created_at) VALUES (?,?,?,?,?,?,?,?)",
        (actor, actor_type, action, target, json.dumps(detail, ensure_ascii=False), prev, h, ts),
    )
    return h


def transition(con: sqlite3.Connection, req: TransitionRequest, rationale: str) -> None:
    """经闸门检查后执行状态转换，并写入 review_decision 与 audit_log。"""
    cur = con.execute(
        "SELECT status FROM model_registry WHERE model_id=? AND version=?", (req.model_id, req.version)
    ).fetchone()
    if cur is None or cur[0] != req.from_status:
        raise ValueError("registry status mismatch")
    check_transition(req)
    with con:
        con.execute(
            "UPDATE model_registry SET status=? WHERE model_id=? AND version=?",
            (req.to_status, req.model_id, req.version),
        )
        for r in req.reviewers:
            con.execute(
                "INSERT INTO review_decision VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    hashlib.sha1(f"{req.model_id}{req.version}{r.name}{_now()}{req.to_status}".encode()).hexdigest(),
                    req.model_id, req.version, req.from_status, req.to_status,
                    r.name, r.actor_type, r.credential, "approve", rationale, _now(),
                ),
            )
        audit(con, req.reviewers[0].name, req.reviewers[0].actor_type, "transition",
              f"{req.model_id}@{req.version}", {"from": req.from_status, "to": req.to_status})


def rollback(con: sqlite3.Connection, model_id: str, actor: str, actor_type: str, reason: str) -> str:
    """把生效版本切回最近一个 validated_research 版本。返回新的生效版本号。"""
    active = con.execute(
        "SELECT version FROM model_registry WHERE model_id=? AND is_active=1", (model_id,)
    ).fetchone()
    target = con.execute(
        "SELECT version FROM model_registry WHERE model_id=? AND status='validated_research' AND is_active=0 "
        "ORDER BY created_at DESC LIMIT 1",
        (model_id,),
    ).fetchone()
    if target is None:
        raise ValueError("no validated_research version to roll back to")
    with con:
        if active:
            con.execute(
                "UPDATE model_registry SET is_active=0, status='rolled_back' WHERE model_id=? AND version=?",
                (model_id, active[0]),
            )
        con.execute("UPDATE model_registry SET is_active=1 WHERE model_id=? AND version=?", (model_id, target[0]))
        audit(con, actor, actor_type, "rollback", model_id,
              {"from": active[0] if active else None, "to": target[0], "reason": reason})
    return target[0]

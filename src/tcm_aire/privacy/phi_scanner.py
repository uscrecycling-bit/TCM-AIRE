"""PHI（受保护健康信息）扫描器：阻止可识别个人信息进入仓库。

用法：python -m tcm_aire.privacy.phi_scanner <路径>   （发现问题时退出码为 1）
误报可在行尾加注释 `phi-scan: allow` 并在 PR 中说明理由。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PATTERNS: dict[str, re.Pattern[str]] = {
    # 边界排除字母数字，避免把 git 哈希、UUID 中的数字串误判为证件号/手机号
    "cn_id_card": re.compile(r"(?<![0-9A-Za-z])[1-9]\d{5}(18|19|20)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![0-9A-Za-z])"),
    "cn_mobile": re.compile(r"(?<![0-9A-Za-z])1[3-9]\d{9}(?![0-9A-Za-z])"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "medical_record_no": re.compile(r"(病历号|住院号|门诊号|MRN)\s*[:：]?\s*[A-Za-z0-9-]{4,}"),
    "patient_name_field": re.compile(r"(患者姓名|病人姓名|patient[_ ]name)\s*[:：=]\s*\S+", re.I),
    "us_ssn": re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
}

SCAN_SUFFIXES = {".py", ".md", ".txt", ".csv", ".json", ".jsonl", ".yaml", ".yml", ".sql", ".tsv", ".html"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
ALLOW_MARK = "phi-scan: allow"
# 允许出现在文档中的项目联系邮箱等
ALLOWED_EMAILS = {"noreply@anthropic.com", "security@example.org"}


def scan_text(text: str) -> list[tuple[int, str, str]]:
    hits = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if ALLOW_MARK in line:
            continue
        for name, pat in PATTERNS.items():
            for m in pat.finditer(line):
                if name == "email" and (m.group(0).lower() in ALLOWED_EMAILS
                                        or m.group(0).lower().endswith("@users.noreply.github.com")):
                    continue
                hits.append((lineno, name, m.group(0)))
    return hits


def scan_path(root: Path) -> list[tuple[Path, int, str, str]]:
    files = [root] if root.is_file() else [
        p for p in root.rglob("*")
        if p.is_file() and p.suffix in SCAN_SUFFIXES and not (set(p.parts) & SKIP_DIRS)
    ]
    out = []
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        out += [(f, *h) for h in scan_text(text)]
    return out


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else ".")
    hits = scan_path(root)
    for f, line, kind, _ in hits:
        # 不回显匹配内容，避免泄露进 CI 日志
        print(f"PHI-RISK {f}:{line} [{kind}]")
    print(f"phi_scanner: {len(hits)} finding(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

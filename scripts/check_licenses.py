"""CI 守卫：data/ 下每个数据文件都必须在 data/LEDGER.yaml 中登记出处与授权。"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
LEDGER = DATA / "LEDGER.yaml"
REQUIRED = {"source_id", "license_id", "title"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".dcm"}


def main() -> int:
    if not DATA.exists():
        print("check_licenses: no data/ directory")
        return 0
    ledger = yaml.safe_load(LEDGER.read_text(encoding="utf-8")) or {} if LEDGER.exists() else {}
    files = ledger.get("files", {}) or {}
    licenses = set((ledger.get("licenses") or {}).keys())
    errors = []
    for p in DATA.rglob("*"):
        if not p.is_file() or p.name in {"LEDGER.yaml", "README.md", ".gitkeep"}:
            continue
        rel = p.relative_to(DATA).as_posix()
        if p.suffix.lower() in IMAGE_SUFFIXES:
            errors.append(f"{rel}: image files must not be committed (use-and-delete policy)")
            continue
        meta = files.get(rel)
        if not meta:
            errors.append(f"{rel}: not registered in LEDGER.yaml")
            continue
        missing = REQUIRED - set(meta)
        if missing:
            errors.append(f"{rel}: missing {sorted(missing)}")
        elif meta["license_id"] not in licenses:
            errors.append(f"{rel}: unknown license {meta['license_id']}")
    for e in errors:
        print(e)
    print(f"check_licenses: {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

"""Fetch registered classics for research and produce receipts without storing source text."""

from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

import yaml

from ..privacy.phi_scanner import scan_text

ROOT = Path(__file__).resolve().parents[3]
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_UNIT = 256 * 1024
UNIT = re.compile(r"[^/]+/(\d{2})_[^/]+/(\d{3})\.md")
ORIGINAL = re.compile(r"(?m)^## 原文\s*$")
HEADING = re.compile(r"(?m)^## ")
REVISION = re.compile(r"[0-9a-f]{40}")
PACKAGED = re.compile(r"[a-z0-9-]+")


class CollectionError(ValueError):
    """A collection check failed before a research receipt could be issued."""


class NoRedirects(HTTPRedirectHandler):
    """The collector only accepts the canonical archive endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Reject redirects away from the pinned archive endpoint."""
        return None


def _download(url: str) -> bytes:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "codeload.github.com":
        raise CollectionError("archive host is not permitted")
    request = Request(url, headers={"User-Agent": "TCM-AIRE research collection"})
    with build_opener(NoRedirects()).open(request, timeout=30) as response:
        content = response.read(MAX_ARCHIVE + 1)
    if len(content) > MAX_ARCHIVE:
        raise CollectionError("archive exceeds collection size limit")
    return content


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _grams(text: str) -> set[str]:
    letters = "".join(c for c in unicodedata.normalize("NFKC", text)
                      if not c.isspace() and not unicodedata.category(c).startswith("P"))
    return {letters[i:i + 12] for i in range(len(letters) - 11)}


def _frozen_benchmark(root: Path) -> set[str]:
    plan = yaml.safe_load((root / "config/benchmarks.yaml").read_text(encoding="utf-8"))
    frozen = set()
    for task, specs in plan["tasks"].items():
        raw = (root / f"data/benchmarks/{task}.jsonl").read_bytes()
        if _sha(raw) != specs["items_sha256"]:
            raise CollectionError(f"frozen benchmark hash mismatch: {task}")
        for line in raw.splitlines():
            frozen.update(_grams(json.loads(line)["case"]["narrative"]))
    if not frozen:
        raise CollectionError("no frozen benchmark text")
    return frozen


def _registered(root: Path, entry: dict, ledger: dict) -> tuple[dict, list[dict]]:
    book = entry["book"]
    repo = entry["repository"]
    if not PACKAGED.fullmatch(book) or not re.fullmatch(r"medicalcloud/[a-z0-9-]+", repo):
        raise CollectionError("unapproved archive path")
    directory = root / "data/classics" / book
    manifest = json.loads((directory / "MANIFEST.json").read_text(encoding="utf-8"))
    origin = manifest["source"]
    if origin["repo"] != f"https://github.com/{repo}" or not REVISION.fullmatch(origin["commit"]):
        raise CollectionError(f"source revision does not match registration: {book}")
    license_id = entry["license_id"]
    if ledger["licenses"].get(license_id, {}).get("allows_redistribution") is not True or not entry["source_id"]:
        raise CollectionError(f"missing redistributable license: {book}")
    rows = []
    for name in ("MANIFEST.json", *manifest["sha256"]):
        if not re.fullmatch(r"[A-Za-z_]+\.(json|jsonl)", name):
            raise CollectionError(f"invalid data filename: {book}")
        known = ledger["files"].get(f"classics/{book}/{name}", {})
        if (known.get("source_id") != entry["source_id"] or known.get("license_id") != license_id
                or known.get("upstream_commit") != origin["commit"] or not known.get("attribution")):
            raise CollectionError(f"missing data provenance: {book}/{name}")
        if name == "MANIFEST.json":
            continue
        raw = (directory / name).read_bytes()
        if _sha(raw) != manifest["sha256"][name] or scan_text(raw.decode()):
            raise CollectionError(f"data hash or privacy check failed: {book}/{name}")
        records = [json.loads(line) for line in raw.splitlines()]
        if name in ("clauses.jsonl", "drugs.jsonl"):
            kind = "clauses" if name == "clauses.jsonl" else "drugs"
            if len(records) != manifest["counts"][kind] or not records:
                raise CollectionError(f"record count mismatch: {book}/{name}")
            rows = records
    if not rows:
        raise CollectionError(f"no validated records: {book}")
    return manifest, rows


def _upstream(raw: bytes, chapters: set[int]) -> tuple[int, str, list[str]]:
    units = {}
    with ZipFile(io.BytesIO(raw)) as archive:
        size = 0
        for member in archive.infolist():
            match = UNIT.fullmatch(member.filename)
            if match is None or int(match[1]) not in chapters:
                continue
            unit = (int(match[1]), int(match[2]))
            size += member.file_size
            if unit in units or member.file_size > MAX_UNIT or size > MAX_ARCHIVE:
                raise CollectionError("invalid, duplicate or oversized source unit")
            text = archive.read(member).decode("utf-8-sig").replace("\r\n", "\n")
            heading = ORIGINAL.search(text)
            original = HEADING.split(text[heading.end():], maxsplit=1)[0].strip() if heading else ""
            if not original or scan_text(original):
                raise CollectionError("missing original text or privacy check failed")
            units[unit] = original
    if {chapter for chapter, _ in units} != chapters:
        raise CollectionError("archive is missing approved chapters")
    ordered = [units[key] for key in sorted(units)]
    digest = _sha(json.dumps(sorted(units.items()), ensure_ascii=False).encode())
    return len(ordered), digest, ordered


def collect(root: Path = ROOT, download: Callable[[str], bytes] = _download) -> dict:
    """Collect only ledger-backed pinned sources and report benchmark overlap."""
    config = yaml.safe_load((root / "config/collection_sources.yaml").read_text(encoding="utf-8"))
    ledger = yaml.safe_load((root / "data/LEDGER.yaml").read_text(encoding="utf-8"))
    declared = config["sources"]
    if not declared or len({row["book"] for row in declared}) != len(declared):
        raise CollectionError("approved sources must be nonempty and unique")
    verified = [(source, *_registered(root, source, ledger)) for source in declared]
    frozen = _frozen_benchmark(root)
    receipts = []
    for source, manifest, rows in verified:
        first_chapter, last_chapter = source["chapters"]
        chapters = set(range(first_chapter, last_chapter + 1))
        commit = manifest["source"]["commit"]
        url = f"https://codeload.github.com/{source['repository']}/zip/{commit}"
        raw = download(url)
        if len(raw) > MAX_ARCHIVE:
            raise CollectionError("archive exceeds collection size limit")
        count, digest, originals = _upstream(raw, chapters)
        if count != len(rows) or digest != source["original_sha256"]:
            raise CollectionError(f"pinned source count or text hash mismatch: {source['book']}")
        overlap = sum(bool(_grams(row.get("text_trad", "") + " " + row.get("text_simp", "")) & frozen)
                      for row in rows)
        upstream_overlap = sum(bool(_grams(original) & frozen) for original in originals)
        receipts.append({"book": source["book"], "source_id": source["source_id"], "license_id": source["license_id"],
                         "source_url": manifest["source"]["repo"], "revision": commit, "source_text_sha256": digest,
                         "source_units": count, "structured_records": len(rows), "benchmark_overlap_records": overlap,
                         "upstream_overlap_units": upstream_overlap, "disposition": "existing_snapshot_research_only"})
    return {"ok": True, "status": "completed", "new_imports": 0, "receipts": receipts}

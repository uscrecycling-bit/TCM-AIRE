import io
from zipfile import ZipFile

import pytest
import yaml

from tcm_aire.research import collection


def archive(members):
    raw = io.BytesIO()
    with ZipFile(raw, "w") as zip_file:
        for name, contents in members:
            zip_file.writestr(name, contents)
    return raw.getvalue()


def test_pinned_archive_keeps_only_original_and_is_stable():
    members = [("repo/01_篇/001.md", "## 原文\n爲䗪蟲\n## 注釋\n忽略"),
               ("repo/02_篇/001.md", "## 原文\n異文")]
    first = collection._upstream(archive(members), {1, 2})
    assert first == collection._upstream(archive(list(reversed(members))), {1, 2})
    assert first[0] == 2 and first[2] == ["爲䗪蟲", "異文"]
    with pytest.raises(collection.CollectionError, match="missing approved chapters"):
        collection._upstream(archive(members), {1, 2, 3})
    with pytest.raises(collection.CollectionError, match="missing original"):
        collection._upstream(archive([("repo/01_篇/001.md", "## 注釋\n缺原文")]), {1})


def test_all_sources_validated_before_any_network_request(monkeypatch):
    root = collection.ROOT
    original = yaml.safe_load

    def invalidate_license(document):
        parsed = original(document)
        if "files" in parsed:
            parsed["files"]["classics/nanjing/clauses.jsonl"].pop("license_id")
        return parsed

    monkeypatch.setattr(collection.yaml, "safe_load", invalidate_license)
    with pytest.raises(collection.CollectionError, match="missing data provenance"):
        collection.collect(root, download=lambda _: pytest.fail("unverified data reached download"))


def test_source_text_change_prevents_a_receipt(monkeypatch):
    monkeypatch.setattr(collection, "_upstream", lambda *_: (398, "0" * 64, []))
    with pytest.raises(collection.CollectionError, match="text hash mismatch"):
        collection.collect(download=lambda _: b"")

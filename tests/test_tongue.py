"""舌象模块测试：用完即删、元数据剥离、质量检查、标签映射、古籍舌象、缺切诊。
全部使用程序生成的合成图片，不含任何真实舌照。"""

import io
import os
import tempfile

import numpy as np
import pytest
from PIL import Image

from tcm_aire.common.contracts import ModuleRequest
from tcm_aire.knowledge.classic_parser import extract_tongue
from tcm_aire.syndrome import engine as syndrome
from tcm_aire.tongue import engine, taxonomy
from tcm_aire.tongue.intake import Consent, ConsentError, IntakeError, ephemeral_image
from tcm_aire.tongue.quality import check


def synthetic_tongue(w=800, h=800, body=(200, 90, 100), bg=(235, 225, 215), noise=12, seed=0) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.full((h, w, 3), bg, dtype=np.float64)
    yy, xx = np.mgrid[0:h, 0:w]
    ellipse = ((xx - w / 2) / (w * 0.3)) ** 2 + ((yy - h / 2) / (h * 0.35)) ** 2 <= 1
    arr[ellipse] = body
    arr += rng.normal(0, noise, arr.shape)
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def to_jpeg(img: Image.Image, exif: bytes | None = None) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, **({"exif": exif} if exif else {}))
    return buf.getvalue()


def fake_gps_exif() -> bytes:
    ex = Image.Exif()
    ex[0x010F] = "TestPhoneMaker"                   # Make
    ex.get_ifd(0x8825)[2] = (31.0, 14.0, 0.0)        # GPSLatitude
    return ex.tobytes()


# ---------- 用完即删 ----------

def test_no_consent_rejected():
    with pytest.raises(ConsentError):
        with ephemeral_image(to_jpeg(synthetic_tongue()), Consent(False)):
            pass


def test_clinical_purpose_rejected():
    with pytest.raises(ConsentError):
        with ephemeral_image(to_jpeg(synthetic_tongue()), Consent(True, purpose="clinical")):
            pass


def _tongue_dirs():
    return {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("tongue_")}


def test_file_deleted_after_use_and_metadata_stripped():
    before = _tongue_dirs()
    events = []
    with ephemeral_image(to_jpeg(synthetic_tongue(), fake_gps_exif()), Consent(True),
                         audit=lambda e, d: events.append((e, d))) as img:
        assert len(_tongue_dirs() - before) == 1     # 处理中存在临时目录
        assert not img.getexif()                     # EXIF/GPS 已剥离
        assert "exif" not in img.info
    assert _tongue_dirs() == before                  # 处理后目录已删除
    assert [e for e, _ in events] == ["tongue_image_received", "tongue_image_deleted"]
    assert all("name" not in d and "hash" not in d for _, d in events)   # 审计不含图片标识


def test_file_deleted_even_on_error():
    before = _tongue_dirs()
    with pytest.raises(RuntimeError):
        with ephemeral_image(to_jpeg(synthetic_tongue()), Consent(True)):
            raise RuntimeError("analysis crashed")
    assert _tongue_dirs() == before


def test_bad_format_rejected():
    buf = io.BytesIO()
    synthetic_tongue(64, 64).save(buf, "BMP")
    with pytest.raises(IntakeError):
        with ephemeral_image(buf.getvalue(), Consent(True)):
            pass


# ---------- 质量检查 ----------

def test_quality_good_photo_passes():
    assert check(synthetic_tongue()).passed


@pytest.mark.parametrize("img,problem", [
    (synthetic_tongue(300, 300), "分辨率过低"),
    (synthetic_tongue(body=(20, 10, 10), bg=(15, 15, 15), noise=2), "光线过暗"),
    (synthetic_tongue(noise=0).resize((40, 40)).resize((800, 800)), "模糊"),
    (synthetic_tongue(body=(20, 200, 20), bg=(30, 220, 30)), "严重偏色"),
])
def test_quality_rejects_bad_photos(img, problem):
    rep = check(img)
    assert not rep.passed and problem in rep.problems and rep.advice


# ---------- 端到端 ----------

def test_analyze_returns_only_features():
    res = engine.analyze(to_jpeg(synthetic_tongue()), Consent(True))
    assert res.outputs["accepted"] and res.outputs["image_retained"] is False
    f = res.outputs["features"]
    assert f["a_mean"] > 20                          # 合成舌体偏红
    assert "研究用途" in res.disclaimer
    assert res.uncertainty == 1.0                    # 占位后端：最大不确定


def test_redder_tongue_has_higher_a():
    pale = engine.analyze(to_jpeg(synthetic_tongue(body=(225, 170, 170))), Consent(True)).outputs["features"]
    red = engine.analyze(to_jpeg(synthetic_tongue(body=(200, 60, 70))), Consent(True)).outputs["features"]
    assert red["a_mean"] > pale["a_mean"]


def test_analyze_bad_photo_gives_advice():
    res = engine.analyze(to_jpeg(synthetic_tongue(300, 300)), Consent(True))
    assert not res.outputs["accepted"] and res.outputs["advice"]


# ---------- 标签体系 ----------

def test_dataset_mapping_valid():
    for label in taxonomy.DATASET_MAPPINGS["tcm_tongue_2025"]:
        code = taxonomy.map_label("tcm_tongue_2025", label)
        assert code is None or code in taxonomy.ALL_CODES


def test_classic_tongue_codes_align_with_taxonomy():
    for phrase in ["舌上白胎滑者", "舌上燥而渴", "舌青", "舌本強", "舌上如胎者"]:
        for t in extract_tongue(phrase):
            for code in t["features"]:
                assert code in taxonomy.ALL_CODES or code in taxonomy.CLASSIC_TO_TAXONOMY, code


# ---------- 缺切诊 ----------

KB = syndrome.SyndromeKnowledge(
    weights={"太陽中風": {"發熱": 0.8, "汗出": 1.0, "惡風": 0.8, "脈浮緩": 1.0},
             "太陽傷寒": {"發熱": 0.8, "無汗": 1.0, "惡寒": 0.8, "脈浮緊": 1.0}},
    methods={"脈浮緩": "切", "脈浮緊": "切", "汗出": "望", "無汗": "望"},
)


def test_missing_pulse_is_unknown_not_negative():
    remote = syndrome.run(ModuleRequest("syndrome", {"symptoms": {"發熱": 2, "汗出": 3, "惡風": 2},
                                                     "modalities": ["望", "闻", "问"]}), KB)
    full = syndrome.run(ModuleRequest("syndrome", {"symptoms": {"發熱": 2, "汗出": 3, "惡風": 2}}), KB)
    assert remote.outputs["top"] == "太陽中風"
    assert remote.outputs["missing_modalities"] == ["切"] and "缺少切诊" in remote.outputs["note"]
    # 远程模式下不因“没有脉象”而压低证候得分
    assert remote.outputs["distribution"]["太陽中風"] >= full.outputs["distribution"]["太陽中風"] - 1e-9
    assert remote.uncertainty > full.uncertainty - 1e-9 + 0.2

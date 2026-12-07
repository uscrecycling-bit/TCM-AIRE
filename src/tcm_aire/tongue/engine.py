"""舌象图像分析（V1.2 基线）：接收 → 质量检查 → 舌体区域 → 颜色特征 → 删除原图。

V1.2 不含训练好的深度模型：舌体分割与分类以 Backend 协议接入（见 docs/design/TONGUE_IMAGE_V1.md），
内置的 CenterCropBackend 仅取画面中心区域，供流水线联调与测试。
输出只是“舌象特征”，不是诊断；后续交由 M3 辨证模型（缺切诊模式）与 M6 安全过滤。
"""

from __future__ import annotations

from typing import Protocol

import numpy as np
from PIL import Image

from ..common.contracts import Evidence, ModuleResult, SafetyReport, SafetyStatus
from .intake import AuditFn, Consent, ephemeral_image
from .quality import check

VERSION = "0.1.0"


class Backend(Protocol):
    name: str

    def tongue_mask(self, img: Image.Image) -> np.ndarray:  # bool 数组，True = 舌体
        ...


class CenterCropBackend:
    """占位后端：取中心 50% 区域。仅用于联调，不代表舌体分割。"""

    name = "center-crop-placeholder"

    def tongue_mask(self, img: Image.Image) -> np.ndarray:
        w, h = img.size
        m = np.zeros((h, w), dtype=bool)
        m[h // 4: 3 * h // 4, w // 4: 3 * w // 4] = True
        return m


def _rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB(0-255) → CIE L*a*b*（D65）。"""
    c = rgb / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], axis=-1)


def color_features(img: Image.Image, mask: np.ndarray) -> dict[str, float]:
    rgb = np.asarray(img.convert("RGB"), dtype=np.float64)[mask]
    if rgb.size == 0:
        raise ValueError("empty tongue mask")
    lab = _rgb_to_lab(rgb)
    return {
        "L_mean": float(lab[:, 0].mean()),
        "a_mean": float(lab[:, 1].mean()),    # 越大越红
        "b_mean": float(lab[:, 2].mean()),    # 越大越黄
        "L_std": float(lab[:, 0].std()),
        "mask_ratio": float(mask.mean()),
    }


def analyze(data: bytes, consent: Consent, backend: Backend | None = None,
            audit: AuditFn | None = None) -> ModuleResult:
    backend = backend or CenterCropBackend()
    with ephemeral_image(data, consent, audit) as img:
        q = check(img)
        if not q.passed:
            return ModuleResult(
                module="tongue", version=VERSION,
                outputs={"accepted": False, "problems": q.problems, "advice": q.advice, "quality": q.metrics},
                safety=SafetyReport(SafetyStatus.PASS),
            )
        feats = color_features(img, backend.tongue_mask(img))
    # 到这里原图已删除，只剩数值特征
    return ModuleResult(
        module="tongue", version=VERSION,
        outputs={"accepted": True, "features": feats, "quality": q.metrics, "backend": backend.name,
                 "image_retained": False},
        evidence=[Evidence("model", backend.name, note="舌体区域来源")],
        uncertainty=None if backend.name != CenterCropBackend.name else 1.0,
    )

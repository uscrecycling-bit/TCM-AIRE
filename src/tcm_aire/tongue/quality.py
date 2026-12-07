"""远程舌照质量检查：不合格的照片直接拒收，并告诉用户如何重拍。

手机拍舌的主要误差来源：光线过暗/过曝、对焦模糊、白平衡偏色与美颜滤镜。
V1.0 为基于统计量的规则检查；色卡检测（颜色校正）在 V1.3 接入。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from PIL import Image

MIN_SIDE = 480


@dataclass
class QualityReport:
    passed: bool
    metrics: dict[str, float]
    problems: list[str] = field(default_factory=list)
    advice: list[str] = field(default_factory=list)


def _laplacian_var(gray: np.ndarray) -> float:
    g = gray.astype(np.float32)
    lap = -4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    return float(lap.var())


def check(img: Image.Image) -> QualityReport:
    w, h = img.size
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
    gray = rgb.mean(axis=2)
    means = rgb.reshape(-1, 3).mean(axis=0)
    metrics = {
        "width": float(w),
        "height": float(h),
        "brightness": float(gray.mean()),
        "overexposed_ratio": float((rgb.max(axis=2) >= 250).mean()),
        "underexposed_ratio": float((rgb.max(axis=2) <= 15).mean()),
        "sharpness": _laplacian_var(gray),
        # 灰世界偏色：三通道均值相对总均值的最大偏离（舌图本身偏红，阈值较宽）
        "color_cast": float(np.abs(means - means.mean()).max() / max(means.mean(), 1.0)),
    }
    problems, advice = [], []
    if min(w, h) < MIN_SIDE:
        problems.append("分辨率过低")
        advice.append("请靠近一些拍摄，让舌头占画面的一半以上")
    if metrics["brightness"] < 60 or metrics["underexposed_ratio"] > 0.4:
        problems.append("光线过暗")
        advice.append("请在白天靠窗的自然光下拍摄，不要用暖色灯")
    if metrics["overexposed_ratio"] > 0.15:
        problems.append("过曝或反光")
        advice.append("请关闭闪光灯，避免强光直射")
    if metrics["sharpness"] < 25:
        problems.append("模糊")
        advice.append("请保持手机稳定，点击舌头对焦后再拍")
    if metrics["color_cast"] > 0.6:
        problems.append("严重偏色")
        advice.append("请关闭美颜与滤镜，使用相机原相机拍摄")
    return QualityReport(not problems, metrics, problems, advice)

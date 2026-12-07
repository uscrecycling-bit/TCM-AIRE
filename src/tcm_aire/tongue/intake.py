"""舌象图片“用完即删”接收层。

原则（见 docs/design/TONGUE_IMAGE_V1.md）：
1. 未获同意不接收。
2. 图片只存在于权限 0700 的临时目录中；读取后立即重编码像素，丢弃 EXIF（含 GPS、设备信息）。
3. 无论分析成功或抛错，退出时都会覆写并删除原文件与临时目录。
4. 审计只记录“收到 / 已删除”事件和时间，不记录图片、文件名或图片哈希。
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

MAX_BYTES = 15 * 1024 * 1024
MAX_SIDE = 2048            # 处理前统一缩放，减少保留的细节
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}

AuditFn = Callable[[str, dict], None]


class ConsentError(PermissionError):
    pass


class IntakeError(ValueError):
    pass


@dataclass(frozen=True)
class Consent:
    granted: bool
    purpose: str = "research"          # 'research'；临床用途在 V1.x 禁用
    retain_for_validation: bool = False  # 仅当用户另行明确同意时为 True（受控环境保留，不入仓库）


def _secure_delete(path: Path) -> None:
    try:
        size = path.stat().st_size
        with path.open("r+b") as fh:
            fh.write(b"\0" * size)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass
    path.unlink(missing_ok=True)


@contextmanager
def ephemeral_image(data: bytes, consent: Consent, audit: AuditFn | None = None) -> Iterator[Image.Image]:
    """接收图片字节，产出已去除元数据的 RGB 图像；离开 with 块即删除。

    with ephemeral_image(upload_bytes, Consent(True)) as img:
        features = analyze(img)
    # 此处原图与临时文件均已删除
    """
    if not consent.granted:
        raise ConsentError("未获用户同意，拒绝接收图片")
    if consent.purpose != "research":
        raise ConsentError("V1.x 仅允许研究用途")
    if len(data) > MAX_BYTES:
        raise IntakeError("图片过大")

    log = audit or (lambda event, detail: None)
    workdir = Path(tempfile.mkdtemp(prefix="tongue_"))
    os.chmod(workdir, 0o700)
    raw = workdir / "upload.bin"
    img: Image.Image | None = None
    try:
        raw.write_bytes(data)
        log("tongue_image_received", {"bytes": len(data)})
        with Image.open(raw) as src:
            if src.format not in ALLOWED_FORMATS:
                raise IntakeError(f"不支持的格式：{src.format}")
            src = ImageOps.exif_transpose(src)          # 先按拍摄方向摆正
            clean = Image.new("RGB", src.size)
            clean.paste(src.convert("RGB"))             # 只拷贝像素，丢弃全部元数据
        clean.thumbnail((MAX_SIDE, MAX_SIDE))
        img = clean
        yield img
    finally:
        if img is not None:
            img.close()
        _secure_delete(raw)
        shutil.rmtree(workdir, ignore_errors=True)
        log("tongue_image_deleted", {"retained": False})

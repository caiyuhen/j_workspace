"""
图片解析：PIL 元数据（尺寸 / 格式 / 字节数）。

图片的「内容理解」仍走既有的 vision / OCR 通道（见 service.py 的
build_vision_parts / ocr_image_items）；本模块只补结构化元数据，使附件在
「文件概要」里能体现图片规模，并为 OCR 文本预留 ``ImageInfo.ocr_text``。
"""
from __future__ import annotations

from pathlib import Path

from .base import ImageInfo, ParsedAttachment
from ..errors import CORRUPTED, EMPTY, make_error

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"})


def parse(path: Path) -> ParsedAttachment:
    suffix = path.suffix.lower()
    result = ParsedAttachment(metadata={"suffix": suffix})
    try:
        size_bytes = path.stat().st_size
    except Exception:  # noqa: BLE001
        size_bytes = 0
    try:
        from PIL import Image  # type: ignore

        with Image.open(str(path)) as img:
            info = ImageInfo(
                name=path.name,
                fmt=(img.format or suffix.lstrip(".")).lower(),
                width=int(img.width),
                height=int(img.height),
                size_bytes=size_bytes,
            )
        result.images.append(info)
        result.metadata.update({
            "image_width": info.width, "image_height": info.height,
            "image_format": info.fmt,
        })
    except Exception as exc:  # noqa: BLE001
        if size_bytes == 0:
            result.error = make_error(EMPTY, detail="图片字节数为 0")
        else:
            result.error = make_error(CORRUPTED, detail=f"PIL 无法识别图片: {type(exc).__name__}: {exc}")
    return result


__all__ = ["parse", "IMAGE_SUFFIXES"]

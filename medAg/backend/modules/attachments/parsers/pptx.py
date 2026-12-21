"""
PPTX 解析：python-pptx（每页文本、shapes 表格、备注、图片元数据）。

产出：
  - text   ：逐页文本（含备注），以「## 第 N 页」分隔，便于注入后模型定位
  - tables ：shapes 中的结构化表格（loc=第 N 页）
  - images ：幻灯片内图片的尺寸/格式/字节数
"""
from __future__ import annotations

from pathlib import Path

from ._ooxml import is_ole2, is_ole_encrypted
from .base import (
    MAX_TABLE_ROWS,
    ImageInfo,
    ParsedAttachment,
    Table,
    clean_text,
    count_words,
    detect_lang,
    truncate_extract,
)
from ..errors import CORRUPTED, ENCRYPTED, EMPTY, make_error


def _iter_shapes(shapes):
    """递归展开组合形状里的子形状（python-pptx 的 GroupShape）。"""
    for shape in shapes:
        if getattr(shape, "shape_type", None) is not None and hasattr(shape, "shapes"):
            yield from _iter_shapes(shape.shapes)
        else:
            yield shape


def _table_from_shape(shape, loc: str) -> Table:
    rows = [[(cell.text or "").strip() for cell in row.cells] for row in shape.table.rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return Table(loc=loc)
    return Table(loc=loc, headers=rows[0], rows=rows[1:MAX_TABLE_ROWS + 1])


def parse(path: Path) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".pptx"})

    if is_ole2(path):
        if is_ole_encrypted(path):
            result.error = make_error(ENCRYPTED, detail="PPTX 加密为 OLE2（EncryptedPackage）")
        else:
            result.error = make_error(CORRUPTED, detail=".pptx 实为 OLE2 容器，非 OOXML")
        return result

    try:
        from pptx import Presentation  # type: ignore

        prs = Presentation(str(path))
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"{type(exc).__name__}: {exc}")
        return result

    slides = list(prs.slides)
    result.metadata["slides"] = len(slides)

    page_blocks = []
    for idx, slide in enumerate(slides, 1):
        loc = f"第 {idx} 页"
        lines = []
        for shape in _iter_shapes(slide.shapes):
            if getattr(shape, "has_table", False):
                table = _table_from_shape(shape, loc)
                if table.headers or table.rows:
                    result.tables.append(table)
                continue
            if getattr(shape, "has_text_frame", False):
                txt = (shape.text_frame.text or "").strip()
                if txt:
                    lines.append(txt)
            image = getattr(shape, "image", None)
            if image is not None:
                try:
                    result.images.append(ImageInfo(
                        name=getattr(shape, "name", "") or f"page{idx}",
                        fmt=str(getattr(image, "ext", "") or "").lstrip("."),
                        width=int(image.size[0]), height=int(image.size[1]),
                        size_bytes=len(image.blob),
                    ))
                except Exception:  # noqa: BLE001
                    pass
        notes = ""
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                notes = (slide.notes_slide.notes_text_frame.text or "").strip()
        except Exception:  # noqa: BLE001
            notes = ""
        if notes:
            lines.append(f"（备注）{notes}")
        if lines:
            page_blocks.append(f"## {loc}\n" + "\n".join(lines))

    text = clean_text("\n\n".join(page_blocks))
    text, truncated = truncate_extract(text)
    if truncated:
        result.warnings.append("正文超过长度上限，已截断")
    result.text = text
    result.metadata["lang"] = detect_lang(text)
    result.metadata["word_count"] = count_words(text)

    if not result.text.strip() and not result.tables and not result.images:
        result.error = make_error(EMPTY, detail="pptx 无可提取的文本/表格/图片")
    return result


__all__ = ["parse"]

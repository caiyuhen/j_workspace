"""
DOCX 解析：python-docx（段落 + 结构化表格 + core_properties）。

加密的 OOXML（.docx/.xlsx/.pptx 加密后整体变为 OLE2 复合文档）会被 python-docx
以异常方式拒绝；此处先做容器探测，给出「已加密」而非「损坏」的明确提示。
"""
from __future__ import annotations

from pathlib import Path

from ._ooxml import is_ole2, is_ole_encrypted
from .base import (
    MAX_TABLE_ROWS,
    ParsedAttachment,
    Table,
    clean_text,
    count_words,
    detect_lang,
    truncate_extract,
)
from ..errors import CORRUPTED, ENCRYPTED, EMPTY, make_error


def _as_str(value) -> str:
    if value is None:
        return ""
    try:
        return value.isoformat()
    except AttributeError:
        return str(value)


def parse(path: Path) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".docx"})

    # 加密的 OOXML 是 OLE2 容器，直接判为加密；异常 OLE2 判为损坏。
    if is_ole2(path):
        if is_ole_encrypted(path):
            result.error = make_error(ENCRYPTED, detail="OOXML 加密为 OLE2（EncryptedPackage）")
        else:
            result.error = make_error(CORRUPTED, detail=".docx 实为 OLE2 容器，非 OOXML")
        return result

    try:
        import docx  # type: ignore
    except Exception as exc:  # noqa: BLE001 - 依赖缺失按不支持处理
        result.error = make_error(CORRUPTED, detail=f"python-docx 不可用: {exc}")
        return result

    try:
        doc = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"{type(exc).__name__}: {exc}")
        return result

    parts = [p.text for p in doc.paragraphs if p.text and p.text.strip()]
    for idx, table in enumerate(doc.tables, 1):
        rows = [[(c.text or "").strip() for c in row.cells] for row in table.rows]
        rows = [r for r in rows if any(r)]
        if not rows:
            continue
        header, body = rows[0], rows[1:MAX_TABLE_ROWS + 1]
        result.tables.append(Table(loc=f"表格{idx}", headers=header, rows=body))

    props = getattr(doc, "core_properties", None)
    if props is not None:
        for key, attr in (("title", "title"), ("author", "author"),
                          ("created", "created"), ("modified", "modified")):
            value = _as_str(getattr(props, attr, None))
            if value:
                result.metadata[key] = value

    text = clean_text("\n".join(parts))
    text, truncated = truncate_extract(text)
    if truncated:
        result.warnings.append("正文超过长度上限，已截断")
    result.text = text
    result.metadata["lang"] = detect_lang(text)
    result.metadata["word_count"] = count_words(text)

    if not result.text.strip() and not result.tables:
        result.error = make_error(EMPTY, detail="docx 无可提取的段落或表格")
    return result


__all__ = ["parse"]

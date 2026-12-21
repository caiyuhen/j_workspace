"""
旧版 Office 二进制真解析：
  - .xls：xlrd（多 sheet 结构化）
  - .doc：olefile 提取 WordDocument 流正文（尽力而为）

背景（设计 §1.1）：`.doc`/`.xls` 原先在 SUPPORTED_SUFFIXES 中，但 python-docx /
openpyxl 读不了 OLE2 二进制，静默返回空文本、无任何提示。这里改为真解析；
确实无法解析时（加密 / 非 OLE2 / 无正文）给出明确错误分类，而不是空结果。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List

from ._ooxml import is_ole2, is_ole_encrypted
from .base import (
    MAX_TABLE_COLS,
    MAX_TABLE_ROWS,
    ParsedAttachment,
    Table,
    clean_text,
    count_words,
    detect_lang,
    truncate_extract,
)
from ..errors import CORRUPTED, ENCRYPTED, EMPTY, make_error

TEXT_SUFFIXES = frozenset({".doc", ".xls"})

# 可读串抽取：允许常见可见字符与 CJK，连续长度 >= 4 视为一段
_RUN_RE = re.compile(r"[^\x00-\x08\x0b\x0c\x0e-\x1f]{4,}")


def _printable_runs(text: str) -> str:
    """从解码后的字节噪音中抽取可读文本段（尽力而为）。"""
    runs: List[str] = []
    seen: set = set()
    for m in _RUN_RE.finditer(text or ""):
        seg = m.group(0).strip()
        # 过滤以控制/替换字符为主、或几乎全是符号的段
        if len(seg) < 4 or sum(ch.isalnum() or ch == " " for ch in seg) < len(seg) * 0.5:
            continue
        if seg in seen:
            continue
        seen.add(seg)
        runs.append(seg)
    return "\n".join(runs)


def _decode_segment(seg: bytes) -> str:
    """按零字节分布判断是 UTF-16LE 还是单字节，再解码。"""
    if not seg:
        return ""
    zero_odd = sum(1 for i in range(1, len(seg), 2) if seg[i] == 0)
    if zero_odd > len(seg) / 4:
        return seg.decode("utf-16-le", errors="ignore")
    try:
        return seg.decode("gbk")
    except Exception:  # noqa: BLE001
        return seg.decode("cp1252", errors="ignore")


def _extract_doc_text(stream: bytes) -> str:
    """从 WordDocument 流中提取正文（Word 6/95 用 fcMin..fcMac，其余做可读串抽取）。"""
    if len(stream) > 0x20 and stream[:2] == b"\xec\xa5":
        fc_min = int.from_bytes(stream[0x18:0x1C], "little")
        fc_mac = int.from_bytes(stream[0x1C:0x20], "little")
        if 0 < fc_min < fc_mac <= len(stream):
            seg = _decode_segment(stream[fc_min:fc_mac])
            if len(seg.strip()) >= 8:
                return seg
    candidates = [
        _printable_runs(stream.decode("cp1252", errors="ignore")),
        _printable_runs(stream.decode("utf-16-le", errors="ignore")),
    ]
    return max(candidates, key=lambda s: len(s))


def _parse_xls(path: Path) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".xls"})
    if is_ole2(path) and is_ole_encrypted(path):
        result.error = make_error(ENCRYPTED, detail="xls 含加密流")
        return result
    try:
        import xlrd  # type: ignore

        book = xlrd.open_workbook(str(path))
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"{type(exc).__name__}: {exc}")
        return result

    sheet_names = list(book.sheet_names())
    for sheet in book.sheets():
        rows: List[List[str]] = []
        for r in range(min(sheet.nrows, MAX_TABLE_ROWS + 1)):
            try:
                values = sheet.row_values(r)
            except Exception:  # noqa: BLE001
                continue
            cells = [_cell_str(v) for v in values][:MAX_TABLE_COLS]
            if any(cells):
                rows.append(cells)
        if rows:
            result.tables.append(Table(loc=sheet.name or "工作表", headers=rows[0], rows=rows[1:]))

    result.metadata["sheets"] = sheet_names
    result.metadata["sheet_count"] = len(sheet_names)
    result.text = "\n".join(f"### 工作表：{name}" for name in sheet_names)
    joined = " ".join(c for t in result.tables for row in t.rows for c in row)
    result.metadata["word_count"] = count_words(joined)
    if not result.tables:
        result.error = make_error(EMPTY, detail="xls 无可提取的工作表数据")
    return result


def _cell_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _parse_doc(path: Path) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".doc"})
    if not is_ole2(path):
        result.error = make_error(CORRUPTED, detail=".doc 非 OLE2 复合文档")
        return result
    if is_ole_encrypted(path):
        result.error = make_error(ENCRYPTED, detail="doc 含加密流")
        return result
    try:
        import olefile  # type: ignore

        if not olefile.isOleFile(str(path)):
            result.error = make_error(CORRUPTED, detail="olefile 判定非 OLE2")
            return result
        with olefile.OleFileIO(str(path)) as ole:
            if not ole.exists("WordDocument"):
                result.error = make_error(CORRUPTED, detail="缺少 WordDocument 流")
                return result
            stream = ole.openstream("WordDocument").read()
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"{type(exc).__name__}: {exc}")
        return result

    text = clean_text(_extract_doc_text(stream))
    text, truncated = truncate_extract(text)
    if truncated:
        result.warnings.append("正文超过长度上限，已截断")
    result.text = text
    result.metadata["lang"] = detect_lang(text)
    result.metadata["word_count"] = count_words(text)
    if not result.text.strip():
        result.error = make_error(
            EMPTY, detail="doc 未提取到可读正文",
            message="未能从该 .doc 文件中提取到可读正文（旧版二进制格式解析能力有限），建议另存为 .docx 后上传",
        )
    return result


def parse(path: Path, suffix: str = "") -> ParsedAttachment:
    suffix = (suffix or path.suffix).lower()
    if suffix == ".xls":
        return _parse_xls(path)
    return _parse_doc(path)


__all__ = ["parse", "TEXT_SUFFIXES"]

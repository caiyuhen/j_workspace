"""
XLSX 解析：openpyxl（多 sheet 结构化 + 维度回退）。

维度回退：部分第三方工具导出的 xlsx 只把 worksheet 维度记成第一列
（如 A1:A53577），read_only 模式下 iter_rows 只返回第一列，会丢失药品名称/
剂量等关键列。此时回退到 read_only=False 重新扫描整表计算真实维度。
"""
from __future__ import annotations

from pathlib import Path

from ._ooxml import is_ole2, is_ole_encrypted
from .base import (
    MAX_TABLE_COLS,
    MAX_TABLE_ROWS,
    ParsedAttachment,
    Table,
    count_words,
)
from ..errors import CORRUPTED, ENCRYPTED, EMPTY, make_error


def _cell_str(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _sheet_needs_fallback(ws) -> bool:
    try:
        return ws.max_column is not None and ws.max_column <= 1
    except Exception:  # noqa: BLE001
        return True


def _load_workbook(path: Path):
    import openpyxl  # type: ignore

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    need_fallback = any(_sheet_needs_fallback(ws) for ws in wb.worksheets)
    if not need_fallback:
        return wb
    # 维度元数据异常：关闭只读句柄，改用非只读模式重新扫描整表计算真实维度。
    wb.close()
    return openpyxl.load_workbook(str(path), read_only=False, data_only=True)


def parse(path: Path) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".xlsx"})

    if is_ole2(path):
        if is_ole_encrypted(path):
            result.error = make_error(ENCRYPTED, detail="XLSX 加密为 OLE2（EncryptedPackage）")
        else:
            result.error = make_error(CORRUPTED, detail=".xlsx 实为 OLE2 容器，非 OOXML")
        return result

    try:
        wb = _load_workbook(path)
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"{type(exc).__name__}: {exc}")
        return result

    sheet_names = list(getattr(wb, "sheetnames", []) or [])
    text_lines = [f"### 工作表：{name}" for name in sheet_names]
    for ws in wb.worksheets:
        rows = []
        for r, row in enumerate(ws.iter_rows(values_only=True)):
            if r > MAX_TABLE_ROWS:
                result.warnings.append(f"工作表「{ws.title}」超过 {MAX_TABLE_ROWS} 行，已截断")
                break
            cells = [_cell_str(v) for v in row][:MAX_TABLE_COLS]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue
        result.tables.append(Table(loc=ws.title or "工作表", headers=rows[0], rows=rows[1:]))
    try:
        wb.close()
    except Exception:  # noqa: BLE001
        pass

    result.metadata["sheets"] = sheet_names
    result.metadata["sheet_count"] = len(sheet_names)
    result.text = "\n".join(text_lines)
    joined = " ".join(c for t in result.tables for row in t.rows for c in row)
    result.metadata["word_count"] = count_words(joined)

    if not result.tables:
        result.error = make_error(EMPTY, detail="xlsx 无可提取的工作表数据")
    return result


__all__ = ["parse"]

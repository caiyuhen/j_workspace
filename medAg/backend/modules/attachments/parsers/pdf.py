"""PDF 解析：pdfplumber（正文 + 表格）→ pypdf 兜底；加密先判定。"""
from __future__ import annotations

import logging
from pathlib import Path

from .base import MAX_TABLE_COLS, MAX_TABLE_ROWS, ParsedAttachment, Table, clean_text, truncate_extract
from ._ooxml import is_pdf_encrypted
from ..errors import CORRUPTED, EMPTY, ENCRYPTED, make_error

logger = logging.getLogger(__name__)

MAX_PAGES = 60


def _rows_to_table(loc: str, raw_rows) -> Table:
    rows = [["" if c is None else str(c).strip() for c in row] for row in (raw_rows or [])]
    rows = [r[:MAX_TABLE_COLS] for r in rows if any(c for c in r)]
    if not rows:
        return Table(loc=loc)
    header, body = rows[0], rows[1:MAX_TABLE_ROWS + 1]
    return Table(loc=loc, headers=header, rows=body)


def parse(path: Path, max_pages: int = MAX_PAGES) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".pdf"})
    if is_pdf_encrypted(path):
        result.error = make_error(ENCRYPTED, detail="pdf /Encrypt 标记")
        return result

    pages_text: list[str] = []
    errored: list[str] = []
    ok_channels = 0  # 成功打开（未整体抛异常）的解析通道数，用于区分「损坏」与「扫描件」

    # ---- 通道 1：pdfplumber（能同时取表格）----
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(str(path)) as pdf:
            ok_channels += 1
            total = len(pdf.pages)
            result.metadata["pages"] = total
            for i, page in enumerate(pdf.pages):
                if i >= max_pages:
                    result.warnings.append(f"仅解析前 {max_pages} 页（共 {total} 页）")
                    break
                try:
                    pages_text.append(page.extract_text() or "")
                except Exception as exc:  # noqa: BLE001
                    errored.append(f"第 {i + 1} 页正文提取失败：{exc}")
                try:
                    for t in page.extract_tables() or []:
                        table = _rows_to_table(f"第 {i + 1} 页", t)
                        if table.headers or table.rows:
                            result.tables.append(table)
                except Exception as exc:  # noqa: BLE001
                    errored.append(f"第 {i + 1} 页表格提取失败：{exc}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("pdfplumber 解析失败 %s: %s", path, exc)
        errored.append(f"pdfplumber: {exc}")

    text = "\n".join(pages_text)

    # ---- 通道 2：pypdf 兜底（pdfplumber 完全没取到文本时）----
    if not text.strip():
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            ok_channels += 1
            result.metadata.setdefault("pages", len(reader.pages))
            text = "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages]).strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("pypdf 兜底解析失败 %s: %s", path, exc)
            errored.append(f"pypdf: {exc}")

    result.warnings.extend(errored[:5])

    if not text.strip() and not result.tables:
        if ok_channels == 0:
            # 两条通道都没能打开文件：判定为损坏（而非「扫描件」）。
            result.error = make_error(CORRUPTED, detail="; ".join(errored[:2]) or "所有解析通道均失败")
        else:
            # 解析通道正常但没有任何文本：典型为扫描件（图片型 PDF）。
            result.error = make_error(
                EMPTY, detail="pdf 无文本层（疑为扫描件）",
                message="该 PDF 没有可提取的文本层（可能是扫描件），请提供可复制文本的版本",
            )
        return result

    text, truncated = truncate_extract(clean_text(text))
    if truncated:
        result.warnings.append("正文超过长度上限，已截断")
    result.text = text
    if not text.strip() and result.tables:
        result.warnings.append("未提取到正文，仅有表格")
    return result


__all__ = ["parse", "MAX_PAGES"]

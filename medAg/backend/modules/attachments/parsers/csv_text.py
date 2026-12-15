"""
CSV / TSV 与纯文本类文件（TXT/MD/JSON/YAML/LOG）解析。

多语言要点（设计 §4）：文本编码统一走 charset_normalizer 探测（回退原固定编码链），
避免 GB18030 / Big5 / UTF-16 等非 UTF-8 文本被 latin-1 误解码成乱码。
CSV/TSV 额外做分隔符嗅探，产出结构化 ``Table``。
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import List, Optional, Tuple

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
from ..errors import EMPTY, make_error

TEXT_SUFFIXES = frozenset({".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".log"})
CSV_SUFFIXES = frozenset({".csv", ".tsv"})

_STRICT_ENCODINGS = ("utf-8-sig", "utf-8")
_FALLBACK_ENCODINGS = ("gb18030", "big5", "latin-1")


def _looks_utf16(raw: bytes) -> bool:
    """是否疑似 UTF-16 字节流（含 BOM，或空字节占比很高）。

    UTF-16 文本含大量 \\x00，若先按 GBK 尝试会被「解码成功但夹带空字符」地误导，
    故这类样本直接交给 charset_normalizer 判定。
    """
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return True
    if len(raw) >= 4:
        return raw.count(0) >= max(2, len(raw) // 4)
    return False


def decode_bytes(raw: bytes) -> Tuple[str, str]:
    """编码探测，返回 (文本, 编码名)。

    顺序：UTF-8 严格 → GBK 严格（非 UTF-16 样本）→ charset_normalizer → 固定回退链。
    先试 GBK 是因为本产品以简体中文为主，GBK/GB18030 是最常见的非 UTF-8 编码；
    而 charset_normalizer 对**很短**的 GBK 样本会误判（如 12 字节被猜成 cp949），
    故 GBK 严格解码优先；charset_normalizer 作为 UTF-16 / Big5 / cp1252 等
    更复杂编码的智能兜底。
    """
    for enc in _STRICT_ENCODINGS:
        try:
            return raw.decode(enc), "utf-8"
        except (UnicodeDecodeError, LookupError):
            continue
    if not _looks_utf16(raw):
        try:
            return raw.decode("gbk"), "gbk"
        except (UnicodeDecodeError, LookupError):
            pass
    try:
        from charset_normalizer import from_bytes  # type: ignore

        best = from_bytes(raw).best()
        if best is not None:
            text = str(best)
            if text:
                return text, (best.encoding or "unknown")
    except Exception:  # noqa: BLE001 - 探测失败回退固定链
        pass
    for enc in _FALLBACK_ENCODINGS:
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except Exception:  # noqa: BLE001
        return b""


def _sniff_delimiter(sample: str, suffix: str) -> str:
    if suffix == ".tsv":
        return "\t"
    try:
        dialect = csv.Sniffer().sniff(sample[:4096], delimiters=",;\t|")
        if dialect and dialect.delimiter:
            return dialect.delimiter
    except Exception:  # noqa: BLE001
        pass
    return ","


def _rows_to_table(loc: str, raw_rows: List[List[str]]) -> Table:
    rows = [[("" if c is None else str(c)).strip() for c in row][:MAX_TABLE_COLS] for row in raw_rows]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return Table(loc=loc)
    return Table(loc=loc, headers=rows[0], rows=rows[1:MAX_TABLE_ROWS + 1])


def parse_csv(path: Path, suffix: str) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": suffix})
    raw = _read_bytes(path)
    if not raw:
        result.error = make_error(EMPTY, detail="csv 文件为空")
        return result
    text, encoding = decode_bytes(raw)
    delimiter = _sniff_delimiter(text, suffix)
    rows: List[List[str]] = []
    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        for i, row in enumerate(reader):
            if i > MAX_TABLE_ROWS:
                result.warnings.append(f"数据行超过 {MAX_TABLE_ROWS} 行，已截断")
                break
            rows.append(row)
    except Exception as exc:  # noqa: BLE001
        result.error = None
        result.text = clean_text(text[:20000])
        result.metadata.update({"encoding": encoding})
        result.warnings.append(f"CSV 结构解析失败，按纯文本处理：{exc}")
        return result

    non_empty = [r for r in rows if any((c or "").strip() for c in r)]
    if non_empty:
        result.tables.append(_rows_to_table("数据表", non_empty))
    result.metadata.update({
        "encoding": encoding,
        "rows": len(non_empty),
        "lang": detect_lang(text),
        "word_count": count_words(text),
    })
    return result


def parse_text(path: Path, suffix: str) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": suffix})
    raw = _read_bytes(path)
    text, encoding = decode_bytes(raw)
    lang = detect_lang(text)
    result.metadata.update({"encoding": encoding, "lang": lang, "word_count": count_words(text)})
    if suffix == ".json":
        try:
            obj = json.loads(text)
            if isinstance(obj, (dict, list)):
                result.metadata["json_root"] = "object" if isinstance(obj, dict) else "array"
        except Exception:  # noqa: BLE001 - 非法 JSON 仍按文本返回
            result.warnings.append("JSON 结构校验失败，按纯文本处理")
    text, truncated = truncate_extract(clean_text(text))
    if truncated:
        result.warnings.append("正文超过长度上限，已截断")
    result.text = text
    if not result.text.strip():
        result.error = make_error(EMPTY, detail="文本文件为空或全部为空白字符")
    return result


def parse(path: Path, suffix: Optional[str] = None) -> ParsedAttachment:
    suffix = (suffix or path.suffix).lower()
    if suffix in CSV_SUFFIXES:
        return parse_csv(path, suffix)
    return parse_text(path, suffix)


__all__ = ["parse", "parse_csv", "parse_text", "decode_bytes", "TEXT_SUFFIXES", "CSV_SUFFIXES"]

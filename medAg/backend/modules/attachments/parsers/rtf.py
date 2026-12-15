"""
RTF 解析：striprtf（缺失时正则兜底）。

RTF 是「{\\rtf ...}」包裹的标记文本，striprtf 能正确剥离控制字与分组；
在没有该库的环境里，用正则粗剥 ``\\控制字`` 与 ``{}`` 分组作为兜底。

编码要点：非 ASCII 正文有两种存在形式——
  1. 直接以原始字节写入（UTF-8 / GBK 中文），需先做编码探测再解码；
  2. 以 ``\\'xx`` 转义写入 ANSI 代码页，需按 ``\\ansicpgN`` 指定的代码页解读。
两种都要处理，否则中文会乱码。
"""
from __future__ import annotations

import re
from pathlib import Path

from ._ooxml import is_rtf
from .base import ParsedAttachment, clean_text, count_words, detect_lang, truncate_extract
from .csv_text import decode_bytes
from ..errors import CORRUPTED, EMPTY, make_error

_CTRL_WORD_RE = re.compile(r"\\[a-zA-Z]+-?\d* ?")
_CTRL_SYM_RE = re.compile(r"\\[^a-zA-Z]")
_HEX_RE = re.compile(r"\\'[0-9a-fA-F]{2}")
_GROUP_RE = re.compile(r"[{}]")
_ANSICPG_RE = re.compile(r"\\ansicpg(\d+)")

# RTF 代码页 → Python 编码名（用于 ``\'xx`` 转义序列的解读）
_CP_TO_ENCODING = {
    "936": "gbk",
    "950": "big5",
    "932": "shift_jis",
    "949": "cp949",
    "1252": "cp1252",
    "65001": "utf-8",
}


def _escape_encoding(raw: bytes) -> str:
    """从 RTF 头部的 ``\\ansicpgN`` 推断转义字节所用代码页，缺省 cp1252。"""
    head = raw[:4096].decode("latin-1", errors="ignore")
    m = _ANSICPG_RE.search(head)
    if m:
        return _CP_TO_ENCODING.get(m.group(1), "cp1252")
    return "cp1252"


def _regex_strip(raw: str) -> str:
    text = _HEX_RE.sub(" ", raw)
    text = _CTRL_WORD_RE.sub(" ", text)
    text = _CTRL_SYM_RE.sub(" ", text)
    text = _GROUP_RE.sub(" ", text)
    return clean_text(text)


def parse(path: Path) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".rtf"})
    try:
        raw = path.read_bytes()
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"读取失败: {exc}")
        return result
    if not raw:
        result.error = make_error(EMPTY, detail="rtf 文件为空")
        return result

    source, source_encoding = decode_bytes(raw)
    result.metadata["encoding"] = source_encoding

    text = ""
    try:
        from striprtf.striprtf import rtf_to_text  # type: ignore

        text = rtf_to_text(source, encoding=_escape_encoding(raw))
    except Exception:  # noqa: BLE001
        text = ""
    if not text.strip():
        # 头非 {\rtf 或 striprtf 失败时，正则兜底
        text = _regex_strip(source)
        if not is_rtf(path):
            result.warnings.append("文件头非 RTF 标记，已按文本尽力提取")

    text, truncated = truncate_extract(clean_text(text))
    if truncated:
        result.warnings.append("正文超过长度上限，已截断")
    result.text = text
    result.metadata["lang"] = detect_lang(text)
    result.metadata["word_count"] = count_words(text)
    if not result.text.strip():
        result.error = make_error(EMPTY, detail="rtf 未提取到正文")
    return result


__all__ = ["parse"]

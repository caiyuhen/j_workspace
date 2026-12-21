"""
附件解析子包。

对外仅需两个入口：
  - ``parse_attachment(path)``：结构化解析（含看门狗超时与错误分类）
  - ``ParsedAttachment`` / ``Table`` / ``ImageInfo`` / ``ParseError``：数据模型
"""
from __future__ import annotations

from .base import ImageInfo, ParsedAttachment, ParseError, Table
from .registry import SUPPORTED_SUFFIXES, is_supported, parse_attachment, supported_suffixes

__all__ = [
    "parse_attachment",
    "is_supported",
    "supported_suffixes",
    "SUPPORTED_SUFFIXES",
    "ParsedAttachment",
    "Table",
    "ImageInfo",
    "ParseError",
]

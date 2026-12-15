"""
附件解析的数据模型。

设计（见设计规格 §3）：
原先解析只产出「一坨扁平纯文本」，无法区分正文/表格/图片/元数据，也无法携带
失败原因。这里用 ``ParsedAttachment`` 承载结构化结果，供
``build_reference_block`` 渲染「文件概要 + 表格 Markdown + 图片清单 + 相关性置顶」。

``ParseError`` 体系在 ``errors.py``（用户可见分类与文案），此处仅重导出，
使解析器只需 ``from .base import ParseError`` 一处导入。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..errors import ParseError  # noqa: F401  （重导出，供解析器统一导入）

__all__ = ["Table", "ImageInfo", "ParsedAttachment", "ParseError",
           "MAX_EXTRACT_CHARS", "MAX_TABLE_ROWS", "MAX_TABLE_COLS",
           "clean_text", "truncate_extract", "detect_lang", "count_words"]

# 单附件抽取文本上限（字符）。超出即截断并写入 warnings，不静默丢弃。
MAX_EXTRACT_CHARS = 20000
# 单个表格的行/列上限（防止畸形表格把内存吃光）。
MAX_TABLE_ROWS = 500
MAX_TABLE_COLS = 64

_MULTI_NL_RE = re.compile(r"\n{3,}")
_TRAILING_WS_RE = re.compile(r"[ \t]+\n")
# CJK 统一表意文字（含扩展 A / 兼容表意）与拉丁词
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def detect_lang(text: str) -> str:
    """粗粒度语种判定：zh / en / zh-en / und（用于元数据标注与切块策略）。"""
    cjk = len(_CJK_RE.findall(text or ""))
    latin = len(_LATIN_WORD_RE.findall(text or ""))
    if cjk and latin:
        # 两种字符都占有相当比例才算混排，避免个别英文术语把中文文本判成混排
        return "zh-en" if min(cjk, latin) >= max(3, 0.15 * (cjk + latin)) else ("zh" if cjk >= latin else "en")
    if cjk:
        return "zh"
    if latin:
        return "en"
    return "und"


def count_words(text: str) -> int:
    """粗估字数：CJK 按字计，西文按词计。"""
    text = text or ""
    return len(_CJK_RE.findall(text)) + len(_LATIN_WORD_RE.findall(text))


def clean_text(text: str) -> str:
    """统一正文清洗：去行尾空白、压缩 3 个以上连续换行。"""
    if not text:
        return ""
    text = _TRAILING_WS_RE.sub("\n", text)
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def truncate_extract(text: str, limit: int = MAX_EXTRACT_CHARS) -> Tuple[str, bool]:
    """按字符上限截断，返回 (文本, 是否被截断)。截断会显式附标记。"""
    if limit > 0 and len(text) > limit:
        return text[:limit] + "\n…（内容过长已截断）", True
    return text, False


@dataclass
class Table:
    """一处结构化表格。loc 为定位信息（页码 / sheet 名 / 幻灯片号）。"""

    loc: str = ""
    headers: List[str] = field(default_factory=list)
    rows: List[List[str]] = field(default_factory=list)

    def to_markdown(self, max_rows: int = 50) -> str:
        """渲染为 Markdown 表格（超行数上限时截断并标注）。"""
        rows = [list(r) for r in self.rows]
        headers = list(self.headers)
        if not headers:
            # 无表头时，把首行提升为表头，保证 Markdown 结构合法
            if rows:
                headers = [str(c) for c in rows.pop(0)]
            else:
                return ""
        width = max(len(headers), max((len(r) for r in rows), default=0))
        headers = [str(c) for c in headers] + [""] * (width - len(headers))

        def _cell(v: Any) -> str:
            return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ").strip()

        lines = ["| " + " | ".join(_cell(c) for c in headers) + " |",
                 "| " + " | ".join("---" for _ in headers) + " |"]
        for r in rows[:max_rows]:
            cells = [_cell(c) for c in r] + [""] * (width - len(r))
            lines.append("| " + " | ".join(cells) + " |")
        if len(rows) > max_rows:
            lines.append(f"| （其余 {len(rows) - max_rows} 行已省略） |")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return {"loc": self.loc, "headers": self.headers,
                "rows": self.rows, "rows_count": len(self.rows)}


@dataclass
class ImageInfo:
    """附件内的一张图片（对外暴露元数据，OCR 文本由现有 vision/OCR 通道补充）。"""

    name: str = ""
    fmt: str = ""
    width: int = 0
    height: int = 0
    size_bytes: int = 0
    ocr_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "fmt": self.fmt, "width": self.width,
                "height": self.height, "size_bytes": self.size_bytes,
                "ocr_text": self.ocr_text}


@dataclass
class ParsedAttachment:
    """一次附件解析的完整结果。"""

    text: str = ""
    tables: List[Table] = field(default_factory=list)
    images: List[ImageInfo] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    error: Optional[ParseError] = None

    # ---- 便捷判定 ----
    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def has_content(self) -> bool:
        return bool((self.text or "").strip()) or bool(self.tables) or bool(self.images)

    def char_count(self) -> int:
        return len(self.text or "")

    def markdown_tables(self, max_tables: int = 8, max_rows: int = 50) -> List[str]:
        """渲染表格为 Markdown 段落列表（供注入块使用）。"""
        out: List[str] = []
        for t in self.tables[:max_tables]:
            md = t.to_markdown(max_rows=max_rows)
            if md:
                head = f"【表格{('：' + t.loc) if t.loc else ''}】"
                out.append(head + "\n" + md)
        if len(self.tables) > max_tables:
            out.append(f"（其余 {len(self.tables) - max_tables} 张表格已省略）")
        return out

    def render_content(self) -> str:
        """线性化的「完整正文」：正文 + 表格 Markdown + 图片清单。

        持久化（``attachment['content']``）与注入均以此为单一来源，
        保证「结构化抽取」不因只取 ``text`` 而丢表格/图片信息。
        """
        parts: List[str] = []
        if (self.text or "").strip():
            parts.append(self.text.strip())
        parts.extend(self.markdown_tables())
        if self.images:
            names = "、".join(f"{i.name}({i.fmt or 'img'},{i.width}x{i.height})" for i in self.images[:20])
            parts.append(f"【图片附件】共 {len(self.images)} 张：{names}")
        return "\n\n".join(parts)

    def summary_lines(self) -> List[str]:
        """「文件概要」行（仅列出确有值的元数据）。"""
        labels = [
            ("pages", "页数"), ("sheets", "工作表数"), ("slides", "幻灯片数"),
            ("title", "标题"), ("author", "作者"), ("created", "创建时间"),
            ("modified", "修改时间"), ("lang", "语言"), ("word_count", "字数"),
            ("rows", "数据行数"), ("suffix", "格式"),
        ]
        lines: List[str] = []
        for key, label in labels:
            value = self.metadata.get(key)
            if value in (None, "", [], {}):
                continue
            if isinstance(value, list):
                value = "、".join(str(v) for v in value[:8])
            lines.append(f"- {label}：{value}")
        if self.tables:
            lines.append(f"- 表格：{len(self.tables)} 张")
        if self.images:
            lines.append(f"- 图片：{len(self.images)} 张")
        return lines

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "tables": [t.to_dict() for t in self.tables],
            "images": [i.to_dict() for i in self.images],
            "metadata": self.metadata,
            "warnings": self.warnings,
            "error": self.error.to_dict() if self.error else None,
        }

"""
语言感知切块（CJK + 拉丁边界）。

背景：把附件正文「按字符硬切」会把中文词语/英文单词拦腰截断，既伤语义又影响
向量检索质量。这里按句子边界切分，并区分 CJK（。！？； 等）与拉丁（. ! ? ;）
标点；单句超长时再按字符硬切兜底。

输出块的 token 上限默认 512（与 bge-m3 的检索粒度匹配，见设计 §5.2）。
"""
from __future__ import annotations

import re
from typing import List

from backend.core.token_budget import estimate_tokens

DEFAULT_MAX_TOKENS = 512
# 句末标点（中英）：保留在句尾
_SENT_END = "。！？；!?;"
_SENT_RE = re.compile(r"[^。！？；!?;\n]+[。！？；!?;]?", re.S)


def _split_sentences(text: str) -> List[str]:
    if not text:
        return []
    parts = [m.group(0).strip() for m in _SENT_RE.finditer(text)]
    return [p for p in parts if p]


def _hard_split(sentence: str, max_tokens: int) -> List[str]:
    """单句超预算时的字符硬切兜底（按 token 估算逐段增长）。"""
    out: List[str] = []
    buf = ""
    for ch in sentence:
        buf += ch
        if estimate_tokens(buf) >= max_tokens:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out


def chunk_text(text: str, max_tokens: int = DEFAULT_MAX_TOKENS,
               overlap_sentences: int = 1) -> List[str]:
    """把文本切成若干 <= max_tokens 的块；块间保留少量句子重叠以免语义断裂。"""
    text = (text or "").strip()
    if not text:
        return []
    if estimate_tokens(text) <= max_tokens:
        return [text]

    sentences: List[str] = []
    for s in _split_sentences(text):
        if estimate_tokens(s) > max_tokens:
            sentences.extend(_hard_split(s, max_tokens))
        else:
            sentences.append(s)

    chunks: List[str] = []
    buf: List[str] = []
    buf_tokens = 0
    for s in sentences:
        st = estimate_tokens(s)
        if buf and buf_tokens + st > max_tokens:
            chunks.append("".join(buf).strip())
            # 重叠：保留末尾若干句，缓解跨块语义截断
            buf = buf[-overlap_sentences:] if overlap_sentences > 0 else []
            buf_tokens = sum(estimate_tokens(x) for x in buf)
        buf.append(s)
        buf_tokens += st
    if buf:
        chunks.append("".join(buf).strip())
    return [c for c in chunks if c]


def chunks_for_content(content: str, max_tokens: int = DEFAULT_MAX_TOKENS) -> List[str]:
    """对「已线性化的附件正文」（text + 表格 Markdown）切块。"""
    return chunk_text(content, max_tokens=max_tokens)


__all__ = ["chunk_text", "chunks_for_content", "DEFAULT_MAX_TOKENS"]

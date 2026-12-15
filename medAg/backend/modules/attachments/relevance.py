"""
附件 ↔ 用户问题 相关性映射（语义优先，词法降级）。

设计（见设计规格 §5.2）：
  1. 把每个附件正文按语言感知切块；
  2. 写入独立 collection（语义通道，复用 rag_service 的 bge-m3）；
  3. 以用户问题检索，**客户端严格按 source 过滤**，取最相关片段；
  4. 语义通道不可用 / 超时 / 空结果 → 词法打分兜底（关键词重合、章节标题命中）；
  5. 请求结束后异步清理临时写入。

整条链 Fail-Safe：任何异常都退回词法结果，绝不阻断对话主流程。
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Dict, List, Tuple

from backend.config import settings

from . import rag_client
from .chunker import DEFAULT_MAX_TOKENS, chunks_for_content

logger = logging.getLogger(__name__)

MAX_CHUNKS_PER_ATTACHMENT = 60        # 单附件最多入向量库的块数（防爆量）
_LATIN_RE = re.compile(r"[a-z0-9]{2,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$", re.M)


# ------------------------------------------------------------------
# 词法通道（降级 / 兜底）
# ------------------------------------------------------------------
def _tokens(text: str) -> set:
    """轻量分词：拉丁词 + CJK 单字 + CJK 双字（bigram），兼顾中英与混排。"""
    low = (text or "").lower()
    latin = set(_LATIN_RE.findall(low))
    cjk = _CJK_RE.findall(low)
    bigrams = {"".join(p) for p in zip(cjk, cjk[1:])}
    return latin | set(cjk) | bigrams


def lexical_snippets(query: str, content: str, top_k: int = 5) -> List[str]:
    """词法打分：按关键词/双字重合度挑出与 query 最相关的片段。"""
    content = (content or "").strip()
    if not content or not (query or "").strip():
        return []
    q_tokens = _tokens(query)
    if not q_tokens:
        return []
    chunks = chunks_for_content(content, max_tokens=DEFAULT_MAX_TOKENS) or [content]
    headings = " ".join(_HEADING_RE.findall(content))
    scored: List[Tuple[float, str]] = []
    for chunk in chunks:
        c_tokens = _tokens(chunk)
        if not c_tokens:
            continue
        overlap = len(q_tokens & c_tokens)
        if overlap == 0:
            continue
        # 归一化：命中数 / sqrt(块长度)，避免长块天然占优
        score = overlap / (len(c_tokens) ** 0.5)
        # 章节标题命中加一点权重
        if headings and (q_tokens & _tokens(headings)):
            score += 0.5
        scored.append((score, chunk))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in scored[:top_k]]


# ------------------------------------------------------------------
# 语义通道（RAG）
# ------------------------------------------------------------------
async def _semantic_rank(query: str, key_chunks: Dict[str, List[str]],
                         top_k: int, collection: str) -> Dict[str, List[str]]:
    """写入独立 collection 并检索；返回 {key: [片段]}（失败返回空 dict）。

    source 名带一次性 run_id（``att:{run_id}:{key}``）：键在各请求间会复用
    （附件下标 0/1/2…），若上一次清理滞后，固定 source 会被本次检索误命中；
    加随机前缀彻底隔离，检索后再按前缀严格归并回 key。
    """
    run_id = uuid.uuid4().hex
    source_of = {key: f"att:{run_id}:{key}" for key in key_chunks}
    try:
        ingested = False
        for key, chunks in key_chunks.items():
            if await rag_client.ingest(chunks, source_of[key], collection):
                ingested = True
        if not ingested:
            return {}

        docs = await rag_client.search(
            query,
            top_k=max(top_k * 2, top_k * len(key_chunks)),
            collection=collection,
            source_filter=list(source_of.values()),
        )
        if not docs:
            return {}

        # 客户端严格按 source 归并（L2 距离，越小越相关）
        grouped: Dict[str, List[Tuple[float, str]]] = {}
        rev = {v: k for k, v in source_of.items()}
        for doc in docs:
            key = rev.get(doc.get("source"))
            text = doc.get("text")
            if key is None or not text:
                continue
            try:
                score = float(doc.get("score"))
            except (TypeError, ValueError):
                score = float("inf")
            grouped.setdefault(key, []).append((score, text))

        out: Dict[str, List[str]] = {}
        for key, pairs in grouped.items():
            pairs.sort(key=lambda x: x[0])
            out[key] = [t for _, t in pairs[:top_k]]
        return out
    finally:
        # 本次写入的临时条目按带 run_id 的 source 精确清理（清理失败仅告警）。
        try:
            await rag_client.delete(list(source_of.values()), collection)
        except Exception as exc:  # noqa: BLE001
            logger.debug("附件相关性临时清理失败: %s", exc)


async def rank_attachments(query: str, items: List[Tuple[str, str]],
                           top_k: int = 5) -> Dict[str, List[str]]:
    """为每个附件挑出与 query 最相关的片段。

    items: [(key, content)]，key 由调用方定义（用于回填到对应附件）。
    返回 {key: [片段, ...]}；语义不可用时全部走词法。
    """
    out: Dict[str, List[str]] = {}
    if not (query or "").strip() or not items:
        return out

    key_chunks: Dict[str, List[str]] = {}
    for key, content in items:
        chunks = chunks_for_content(content or "", max_tokens=DEFAULT_MAX_TOKENS)
        if chunks:
            key_chunks[key] = chunks[:MAX_CHUNKS_PER_ATTACHMENT]

    if key_chunks and getattr(settings, "ATTACHMENT_RELEVANCE_ENABLED", True):
        collection = getattr(settings, "RAG_ATTACHMENT_COLLECTION", "medag_attachments")
        try:
            out = await _semantic_rank(query, key_chunks, top_k, collection)
        except Exception as exc:  # noqa: BLE001
            logger.debug("语义相关性失败，降级词法: %s", exc)
            out = {}

    # 词法兜底：语义未覆盖的附件补上
    lexical_fallback_keys: List[str] = []
    for key, content in items:
        if not out.get(key):
            snippets = lexical_snippets(query, content or "", top_k)
            if snippets:
                out[key] = snippets
                lexical_fallback_keys.append(key)
    if lexical_fallback_keys:
        # 同一批附件可能混用「语义」与「词法」两种打分口径，片段质量不可比，
        # 旧实现对该降级完全静默。返回结构契约要求只以附件 key 为键
        # （调用方按 .get(key) 取片段），故此处以日志显式记录降级项，
        # 供审计/排查，避免降级被隐藏。
        logger.info(
            "附件相关性降级：以下附件语义通道未覆盖，已改用词法打分: %s",
            lexical_fallback_keys,
        )
    return out


__all__ = ["rank_attachments", "lexical_snippets", "MAX_CHUNKS_PER_ATTACHMENT"]

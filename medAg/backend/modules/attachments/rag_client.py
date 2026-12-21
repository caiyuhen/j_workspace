"""
rag_service 瘦客户端（附件相关性映射专用）。

设计（见设计规格 §5）：
  - 复用 rag_service 的 bge-m3 语义能力，但写入**独立 collection**（默认
    ``medag_attachments``），与医学文献库隔离；
  - 所有调用 **Fail-Safe**：任何异常/超时/非 2xx 都静默降级（返回空），
    由 ``relevance.py`` 的词法通道兜底，绝不阻断对话主流程。

接口（与 RAG_Project/server.py 约定）：
  - POST /ingest/chunks  {chunks, source, flush, collection}
  - POST /search         {query, top_k, filters, retrieval_methods, summarize, collection}
  - POST /delete         {sources, collection}
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from backend.config import settings

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 8.0


def _base_url() -> str:
    return (getattr(settings, "RAG_SERVICE_URL", "") or "").rstrip("/")


async def ingest(chunks: List[str], source: str, collection: Optional[str] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> bool:
    """把切块写入指定集合。成功返回 True，任何失败返回 False。"""
    base = _base_url()
    chunks = [c for c in (chunks or []) if c and c.strip()]
    if not base or not chunks or not source:
        return False
    payload = {
        "chunks": chunks,
        "source": source,
        # 附件集合以 Strong 一致性建立，写入后即刻可检索，无需 flush
        # （该 Milvus 上新建集合 flush 会长时间报 channel not found）。
        "flush": False,
        "collection": collection or getattr(settings, "RAG_ATTACHMENT_COLLECTION", None),
    }
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base}/ingest/chunks", json=payload)
            return resp.status_code == 200
    except Exception as exc:  # noqa: BLE001 - 语义通道不可用即降级
        logger.debug("rag_client.ingest 失败（降级词法）: %s", exc)
        return False


async def search(query: str, top_k: int = 5, collection: Optional[str] = None,
                 source_filter: Optional[List[str]] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> List[Dict[str, Any]]:
    """在指定集合内检索，按 source 过滤，返回命中文档列表（含 text/source/score）。"""
    base = _base_url()
    if not base or not (query or "").strip():
        return []
    payload: Dict[str, Any] = {
        "query": query,
        "top_k": max(1, int(top_k)),
        "summarize": False,
        "use_pubmed": False,
        "use_external_api": False,
        "return_citations": False,
        "retrieval_methods": ["milvus"],
        "collection": collection or getattr(settings, "RAG_ATTACHMENT_COLLECTION", None),
    }
    if source_filter:
        payload["filters"] = {"source": list(source_filter)}
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base}/search", json=payload)
            if resp.status_code != 200:
                return []
            data = resp.json()
            results = data.get("results") or []
            return [r for r in results if isinstance(r, dict)]
    except Exception as exc:  # noqa: BLE001
        logger.debug("rag_client.search 失败（降级词法）: %s", exc)
        return []


async def delete(sources: List[str], collection: Optional[str] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> bool:
    """按 source 清理指定集合内条目（请求结束后的临时清理）。"""
    base = _base_url()
    sources = [s for s in (sources or []) if s]
    if not base or not sources:
        return False
    payload = {
        "sources": sources,
        "collection": collection or getattr(settings, "RAG_ATTACHMENT_COLLECTION", None),
    }
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base}/delete", json=payload)
            return resp.status_code == 200
    except Exception as exc:  # noqa: BLE001 - 清理失败仅告警
        logger.debug("rag_client.delete 失败: %s", exc)
        return False


__all__ = ["ingest", "search", "delete", "DEFAULT_TIMEOUT"]

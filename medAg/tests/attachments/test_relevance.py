"""
附件 ↔ 问题 相关性映射（设计 §5）与切块（§5.2）。

重点验证 **Fail-Safe 语义**：语义通道（RAG 独立 collection）不可用时，
必须静默降级为词法打分，绝不抛错、绝不阻断主流程。
"""
from __future__ import annotations

import asyncio

from backend.config import settings
from backend.core.token_budget import estimate_tokens
from backend.modules.attachments import rag_client, relevance
from backend.modules.attachments.chunker import chunk_text, chunks_for_content

ZH = (
    "本研究为随机、双盲、安慰剂对照的Ⅲ期临床试验，主要终点为无进展生存期（PFS）。"
    "次要终点包括总生存期与客观缓解率，随访时间为 24 个月。"
    "安全性分析纳入所有至少接受一次给药的受试者。"
)


# ------------------------------------------------------------------
# 切块
# ------------------------------------------------------------------
def test_chunk_short_text_single_chunk():
    assert chunk_text("短文本。") == ["短文本。"]


def test_chunk_long_text_respects_token_budget():
    text = (ZH + "研究者发起的多中心研究。") * 40
    chunks = chunk_text(text, max_tokens=128)
    assert len(chunks) > 1
    assert all(estimate_tokens(c) <= 128 for c in chunks)
    assert "".join(chunks)


def test_chunks_for_content_ignores_blank():
    assert chunks_for_content("") == []
    assert chunks_for_content("   \n  ") == []


# ------------------------------------------------------------------
# 词法通道
# ------------------------------------------------------------------
def test_lexical_snippets_ranks_by_overlap():
    # 拉丁填充把内容推过 512 token 阈值以强制切块；填充词不含查询词，
    # 故「与问题相关的句子所在块」应被排到最前，无关章节应落选。
    filler = "The safety analysis included all subjects who received at least one dose. " * 40
    content = ("# 研究设计\n" + ZH + "\n\n" + filler
               + "\n\n# 统计分析\n所有分析均基于 ITT 人群，采用分层 Cox 模型估计风险比。")
    snippets = relevance.lexical_snippets("无进展生存期 PFS 主要终点", content, top_k=1)
    assert snippets, "应命中与问题相关的片段"
    assert "无进展生存期" in snippets[0]
    assert "分层 Cox" not in snippets[0]


def test_lexical_snippets_empty_query_or_content():
    assert relevance.lexical_snippets("", ZH) == []
    assert relevance.lexical_snippets("样本量", "") == []


def test_lexical_tokens_include_cjk_bigrams():
    tokens = relevance._tokens("无进展生存期")
    assert "无进" in tokens and "进展" in tokens and "无" in tokens


# ------------------------------------------------------------------
# 语义通道 Fail-Safe（RAG 不可用 → 词法兜底）
# ------------------------------------------------------------------
def test_rag_client_ingest_failsafe_without_base(monkeypatch):
    monkeypatch.setattr(settings, "RAG_SERVICE_URL", "")
    assert asyncio.run(rag_client.ingest(["x"], "src")) is False
    assert asyncio.run(rag_client.search("q")) == []
    assert asyncio.run(rag_client.delete(["src"])) is False


def test_rank_attachments_falls_back_to_lexical(monkeypatch):
    """语义通道不可用（空 base）时，仍返回每个附件的词法相关片段。"""
    monkeypatch.setattr(settings, "RAG_SERVICE_URL", "")
    monkeypatch.setattr(settings, "ATTACHMENT_RELEVANCE_ENABLED", True)

    items = [("att0", ZH),
             ("att1", "# 统计分析\n主要终点采用分层 Cox 模型估计风险比。")]
    out = asyncio.run(relevance.rank_attachments("主要终点 无进展生存期", items, top_k=2))
    assert set(out) == {"att0", "att1"}
    assert any("无进展生存期" in s for s in out["att0"])
    assert out["att1"] and all(s.strip() for s in out["att1"])


def test_rank_attachments_disabled_purely_lexical(monkeypatch):
    monkeypatch.setattr(settings, "ATTACHMENT_RELEVANCE_ENABLED", False)
    out = asyncio.run(relevance.rank_attachments("客观缓解率", [("k", ZH)], top_k=1))
    assert out.get("k") and "客观缓解率" in out["k"][0]


def test_rank_attachments_empty_query_returns_empty():
    assert asyncio.run(relevance.rank_attachments("", [("k", ZH)])) == {}
    assert asyncio.run(relevance.rank_attachments("q", [])) == {}

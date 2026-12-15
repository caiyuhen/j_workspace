"""
token 压缩层单元测试

覆盖：
  1. estimate_tokens：空串 / 纯 ASCII / 纯 CJK / 混合
  2. truncate_to_tokens：预算内原样、超预算截断、marker 计入、边界
  3. allocate_tokens：公平分配、总量不超、小项结余让渡
  4. build_reference_block（token 预算版，async）：
     - 短资料不压缩
     - 中等资料本地截断
     - 超硬阈值触发 LLM 摘要（用 FakeLLM 验证）
     - LLM 不可用时回退本地截断（Fail-Safe）
     - 空资料占位不被预算消耗
     - 总量预算约束下不会爆表

全部为纯断言，无 DB / 网络依赖；LLM 用 Fake 对象替代。
"""
from __future__ import annotations

import asyncio

import pytest

from backend.core.token_budget import (
    allocate_tokens,
    estimate_tokens,
    truncate_to_tokens,
)
from backend.modules.attachments import service as att_service


# ============================================================
# 1. estimate_tokens
# ============================================================
class TestEstimateTokens:
    def test_empty(self):
        assert estimate_tokens("") == 0

    def test_pure_ascii(self):
        # 40 个 ASCII 字符 ≈ 10 tokens（4 字符/token），+1 保守余量
        assert estimate_tokens("a" * 40) == 11

    def test_pure_cjk(self):
        # 15 个中文字 ≈ 10 tokens（1.5 字/token），+1
        assert estimate_tokens("中" * 15) == 11

    def test_mixed_between(self):
        cjk = estimate_tokens("中" * 30)      # 21
        ascii_ = estimate_tokens("a" * 30)    # 8
        mixed = estimate_tokens("中" * 15 + "a" * 15)
        assert ascii_ < mixed < cjk

    def test_monotonic(self):
        short = estimate_tokens("中" * 10)
        long = estimate_tokens("中" * 100)
        assert long > short

    def test_emoji_not_underestimated(self):
        # B 方案：emoji 属「其他」类，保守按 1 字符/token，不再被低估 4 倍
        n = 1000
        assert estimate_tokens("😀" * n) >= n

    def test_cyrillic_not_underestimated(self):
        # 西里尔字母属「其他」类，保守折算（真实 ≈2-3 字符/token，此处更保守）
        text = "привет" * 100  # 600 字符
        assert estimate_tokens(text) >= 600

    def test_symbols_conservative(self):
        # 特殊符号（非 ASCII 非 CJK）
        text = "★☆♦♣" * 50
        assert estimate_tokens(text) >= len(text)

    def test_buckets_distinct(self):
        # 同样 100 字符，CJK 估算 > ASCII 估算
        assert estimate_tokens("中" * 100) > estimate_tokens("a" * 100)


# ============================================================
# 2. truncate_to_tokens
# ============================================================
class TestTruncateToTokens:
    def test_within_budget_unchanged(self):
        text = "短文本"
        assert truncate_to_tokens(text, 100) == text

    def test_over_budget_truncated_with_marker(self):
        text = "中" * 300
        out = truncate_to_tokens(text, 50)
        assert out.endswith("（已截断）")
        assert estimate_tokens(out) <= 50

    def test_zero_budget_returns_empty(self):
        assert truncate_to_tokens("中" * 100, 0) == ""

    def test_result_never_exceeds_budget(self):
        for budget in (5, 20, 100, 500):
            out = truncate_to_tokens("中" * 2000, budget)
            assert estimate_tokens(out) <= budget

    def test_invariant_strict_across_small_budgets(self):
        # 回归：极小预算下「正文+marker」曾超限 1 token（估算非严格可加）
        text = "中" * 500 + "abc" * 200
        for budget in range(1, 60):
            out = truncate_to_tokens(text, budget)
            assert estimate_tokens(out) <= budget, f"budget={budget} 超限"

    def test_budget_smaller_than_marker_returns_empty(self):
        assert truncate_to_tokens("中" * 100, 3) == ""


# ============================================================
# 3. allocate_tokens
# ============================================================
class TestAllocateTokens:
    def test_empty(self):
        assert allocate_tokens([], 100) == []

    def test_sum_never_exceeds_total(self):
        sizes = [1000, 5000, 30000]
        budgets = allocate_tokens(sizes, 8000)
        assert sum(budgets) <= 8000

    def test_each_not_exceed_own_size(self):
        sizes = [10, 5000]
        budgets = allocate_tokens(sizes, 8000)
        assert budgets[0] <= 10
        assert budgets[1] <= 5000

    def test_small_item_leaves_remainder_to_next(self):
        # 第一项很小，结余应让给第二项
        sizes = [1, 100000]
        budgets = allocate_tokens(sizes, 1000)
        assert budgets[0] == 1
        assert budgets[1] == 999


# ============================================================
# 4. build_reference_block（token 预算版）
# ============================================================
class _FakeLLM:
    """可控 Fake LLM：记录调用次数，返回固定摘要。"""

    def __init__(self, available=True, summary="【摘要】关键结论保留。"):
        self.available = available
        self.summary = summary
        self.calls = 0

    def is_available(self):
        return self.available

    async def chat_completion(self, messages, temperature=0.1, **kwargs):
        self.calls += 1
        return self.summary


class TestBuildReferenceBlock:
    def test_empty_returns_empty(self):
        assert asyncio.run(att_service.build_reference_block([])) == ""

    def test_short_content_not_compressed(self):
        atts = [{"kind": "file", "title": "t", "content": "很短的内容"}]
        block = asyncio.run(att_service.build_reference_block(atts))
        assert "很短的内容" in block
        assert "资料 1" in block
        assert "【用户问题】" not in block  # 标记由 main.py 追加，不在此处

    def test_medium_content_local_truncated_no_llm(self):
        # 长度 > item_max(4000) 但 <= 硬阈值(8000)：本地截断，不调 LLM
        llm = _FakeLLM()
        content = "中" * 9000  # ≈6000 tokens
        atts = [{"kind": "file", "title": "t", "content": content}]
        block = asyncio.run(att_service.build_reference_block(atts, llm_service=llm))
        assert "已截断" in block
        assert llm.calls == 0  # 未触发 LLM

    def test_oversize_triggers_llm_summary(self):
        # 长度 > 硬阈值(8000 tokens)：触发 LLM 摘要
        llm = _FakeLLM(summary="【摘要】这是压缩后的要点。")
        content = "中" * 20000  # ≈13333 tokens > 8000
        atts = [{"kind": "file", "title": "t", "content": content}]
        block = asyncio.run(att_service.build_reference_block(atts, llm_service=llm))
        assert llm.calls == 1
        assert "【摘要】" in block

    def test_oversize_falls_back_when_llm_unavailable(self):
        llm = _FakeLLM(available=False)
        content = "中" * 20000
        atts = [{"kind": "file", "title": "t", "content": content}]
        block = asyncio.run(att_service.build_reference_block(atts, llm_service=llm))
        assert llm.calls == 0
        assert "已截断" in block

    def test_llm_exception_falls_back(self):
        class _BoomLLM(_FakeLLM):
            async def chat_completion(self, messages, temperature=0.1, **kwargs):
                raise RuntimeError("boom")

        llm = _BoomLLM()
        content = "中" * 20000
        atts = [{"kind": "file", "title": "t", "content": content}]
        block = asyncio.run(att_service.build_reference_block(atts, llm_service=llm))
        assert "已截断" in block  # 回退成功，未抛异常

    def test_empty_content_placeholder_not_counted(self):
        atts = [
            {"kind": "image", "title": "img", "content": ""},
            {"kind": "file", "title": "doc", "content": "正文内容"},
        ]
        block = asyncio.run(att_service.build_reference_block(atts))
        assert "图片附件" in block
        assert "正文内容" in block

    def test_total_budget_respected(self):
        # 多条超长资料，总量预算 500 tokens
        atts = [
            {"kind": "file", "title": f"doc{i}", "content": "中" * 5000}
            for i in range(3)
        ]
        block = asyncio.run(
            att_service.build_reference_block(atts, max_total_tokens=500)
        )
        # 参考资料正文部分（去掉固定头尾）不应超预算太多
        assert estimate_tokens(block) <= 700


# ============================================================
# 5. build_history_messages（多轮历史压缩）
# ============================================================
class _FakeMsg:
    """模拟 ORM 消息对象（带 role / content 属性）。"""

    def __init__(self, role, content):
        self.role = role
        self.content = content


class TestBuildHistoryMessages:
    def test_empty(self):
        assert att_service.build_history_messages([]) == []

    def test_role_mapping_ai_to_assistant(self):
        out = att_service.build_history_messages([("ai", "你好")])
        assert out == [{"role": "assistant", "content": "你好"}]

    def test_user_role_kept(self):
        out = att_service.build_history_messages([("user", "问题")])
        assert out == [{"role": "user", "content": "问题"}]

    def test_skip_system_and_unknown_and_empty(self):
        pairs = [
            ("system", "系统提示"),
            ("tool", "工具输出"),
            ("user", "   "),
            ("user", "有效问题"),
        ]
        out = att_service.build_history_messages(pairs)
        assert out == [{"role": "user", "content": "有效问题"}]

    def test_accepts_orm_like_objects(self):
        out = att_service.build_history_messages([
            _FakeMsg("user", "你好"),
            _FakeMsg("ai", "你好，有什么可以帮你？"),
        ])
        assert [m["role"] for m in out] == ["user", "assistant"]

    def test_per_message_truncation(self):
        out = att_service.build_history_messages(
            [("user", "中" * 3000)], per_message_tokens=50
        )
        assert len(out) == 1
        assert estimate_tokens(out[0]["content"]) <= 50

    def test_total_budget_keeps_recent_and_digests_older(self):
        # 三条各约 200 tokens 的消息，总预算 150 → 最近一条按预算截断保留，
        # 更早轮次不再静默丢弃，而是压缩为一条「早期对话要点」系统消息。
        pairs = [("user", f"第{i}条" + "中" * 300) for i in range(3)]
        out = att_service.build_history_messages(pairs, max_total_tokens=150)
        assert out[0]["role"] == "system"
        assert "早期对话要点" in out[0]["content"]
        body = [m for m in out if m["role"] != "system"]
        assert len(body) == 1
        # 保留的应是最近一条
        assert "第2条" in body[0]["content"]
        assert estimate_tokens(body[0]["content"]) <= 150

    def test_order_preserved_within_budget(self):
        pairs = [("user", "第一问"), ("ai", "第一答"), ("user", "第二问")]
        out = att_service.build_history_messages(pairs)
        assert [m["content"] for m in out] == ["第一问", "第一答", "第二问"]

    def test_failsafe_on_bad_item(self):
        # 不可迭代 / 无 role 的对象不应抛异常
        out = att_service.build_history_messages([12345, None, ("user", "有效")])
        assert out == [{"role": "user", "content": "有效"}]


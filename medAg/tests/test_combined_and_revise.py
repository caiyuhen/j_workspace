"""
组合提问（docx 项 1）与「在原方案上直接修改」（docx 项 3-2）回归测试。

覆盖：
1. _split_intent_clauses：按连接词/标点拆分，且「合并」等含「并」复合词不被误切。
2. _handle_combined_intents：同一句含 ≥2 个可执行模块时合并结果；
   单意图 / 仅一个可执行模块时返回 None（交回单意图分派）。
3. _dispatch_module_action：protocol_generation 分支优先走「修订」handler。
4. _handle_protocol_revise_action：解析附件里的方案正文 + 用户修改要求，
   对话只回摘要、完整优化稿挂 data['_deliverable_content']。
"""

from __future__ import annotations

import asyncio
import sys

sys.path.insert(0, "/home/user/medAg")

from backend.core.agents.research_agent import ResearchAgent


class _FakeLLM:
    """最简 LLM 替身：is_available 可控，chat_completion 返回预置文本。"""

    def __init__(self, available=True, reply="优化后的完整研究方案正文"):
        self.available = available
        self.reply = reply
        self.calls = 0

    def is_available(self):
        return self.available

    async def chat_completion(self, messages, temperature=0.1, **kwargs):
        self.calls += 1
        return self.reply


def _injected_protocol_message(user_query: str, protocol_title="某研究方案.docx"):
    """构造与 main.py 注入后一致的 message：参考资料块 + 【用户问题】。"""
    block = (
        "以下是用户随本次提问附带的参考资料，请优先基于这些资料作答，"
        "引用时标明资料序号；资料中没有的信息不要臆造。\n\n"
        f"### 资料 1｜文件：{protocol_title}\n"
        f"来源：{protocol_title}\n"
        "原方案正文：本研究拟纳入 200 例受试者，随机分组比较两组疗效，\n"
        "主要终点为 PFS，次要终点为 OS 与安全性。\n\n"
        "————以上为参考资料————\n\n"
        f"【用户问题】\n{user_query}"
    )
    return block


class TestSplitIntentClauses:

    def test_splits_on_bare_bing_and_punctuation(self):
        agent = ResearchAgent()
        clauses = agent._split_intent_clauses("帮我检索文献并生成研究方案")
        assert clauses == ["帮我检索文献", "生成研究方案"]

    def test_bing_compound_not_split(self):
        agent = ResearchAgent()
        # 「合并」里的「并」不应被当作连接词切开；真正作连接词的是后面的「并」
        clauses = agent._split_intent_clauses("合并两组数据并生成报告")
        assert "合并两组数据" in clauses
        assert "生成报告" in clauses
        assert all(c != "合" for c in clauses)


class TestCombinedIntents:

    def _fake_dispatch(self, monkeypatch, agent):
        async def _dispatch(module, message, suggestions):
            return {
                "reply": f"结果-{module}",
                "suggestions": suggestions,
                "data": {"module": module},
                "module": module,
            }

        monkeypatch.setattr(agent, "_dispatch_module_action", _dispatch)

    def test_two_modules_merged(self, monkeypatch):
        agent = ResearchAgent()
        self._fake_dispatch(monkeypatch, agent)
        res = asyncio.run(
            agent._handle_combined_intents("帮我检索文献并生成研究方案", [])
        )
        assert res is not None
        # 两个子结果都出现在合并回复里，且带中文分节标题
        assert "文献检索" in res["reply"]
        assert "研究方案" in res["reply"]
        assert res["data"]["_combined_modules"] == [
            "literature_search", "protocol_generation"
        ]
        # 纯轻量子结果合并不应被当作交付物质检
        assert res.get("_fallback_qa") is True

    def test_single_intent_returns_none(self):
        agent = ResearchAgent()
        assert asyncio.run(
            agent._handle_combined_intents("帮我检索乳腺癌相关文献", [])
        ) is None

    def test_connector_but_one_actionable_module_returns_none(self):
        agent = ResearchAgent()
        # 第二子句是通用表述，无第二个可执行模块
        assert asyncio.run(
            agent._handle_combined_intents("帮我检索文献并给出关键结论", [])
        ) is None

    def test_embedded_step_not_split_from_deliverable(self, monkeypatch):
        agent = ResearchAgent()

        async def _dispatch(module, message, suggestions):  # 不应被调用
            raise AssertionError("交付物 + 内嵌环节不应走组合分派")

        monkeypatch.setattr(agent, "_dispatch_module_action", _dispatch)
        # 「样本量估算依据」是研究方案的内嵌小节，不是第二个独立请求
        assert asyncio.run(
            agent._handle_combined_intents("请制定研究方案并说明样本量估算依据", [])
        ) is None

    def test_promotes_deliverable_content(self, monkeypatch):
        agent = ResearchAgent()

        async def _dispatch(module, message, suggestions):
            data = {"module": module}
            if module == "protocol_generation":
                data["_deliverable_content"] = "完整方案正文……"
            return {"reply": f"结果-{module}", "suggestions": suggestions,
                    "data": data, "module": module}

        monkeypatch.setattr(agent, "_dispatch_module_action", _dispatch)
        res = asyncio.run(
            agent._handle_combined_intents("帮我检索文献并生成研究方案", [])
        )
        assert res is not None
        # 含完整交付物时：顶层透出供 feedback() 落盘，module 对齐为交付物模块
        assert res["data"]["_deliverable_content"] == "完整方案正文……"
        assert res["module"] == "protocol_generation"
        assert res.get("_fallback_qa") is not True


class TestDispatchModuleAction:

    def test_protocol_prefers_revise(self, monkeypatch):
        agent = ResearchAgent()

        async def _revise(message):
            return {"reply": "已按上传方案修改", "data": {"ok": True}}

        async def _generate(message):  # 不应被调用
            raise AssertionError("有修订请求时不应走从零生成")

        monkeypatch.setattr(agent, "_handle_protocol_revise_action", _revise)
        monkeypatch.setattr(agent, "_handle_protocol_action", _generate)
        res = asyncio.run(
            agent._dispatch_module_action("protocol_generation", "优化方案", [])
        )
        assert res is not None
        assert res["module"] == "protocol_generation"
        assert res["reply"] == "已按上传方案修改"

    def test_unknown_module_returns_none(self):
        agent = ResearchAgent()
        assert asyncio.run(
            agent._dispatch_module_action("general", "随便问问", [])
        ) is None


class TestProtocolRevise:

    def test_revise_outputs_optimized_deliverable(self):
        llm = _FakeLLM(reply="## 研究背景\n优化后的完整方案……")
        agent = ResearchAgent(llm_service=llm)
        msg = _injected_protocol_message("请优化这份研究方案的样本量与统计方法")
        res = asyncio.run(agent._handle_protocol_revise_action(msg))
        assert res is not None
        assert llm.calls == 1
        # 对话只回摘要，不铺开完整正文
        assert "研究方案优化完成" in res["reply"]
        assert "优化后的完整方案" not in res["reply"]
        # 完整优化稿挂在 data 上供落盘
        assert res["data"]["_deliverable_content"] == "## 研究背景\n优化后的完整方案……"

    def test_revise_without_attachment_returns_none(self):
        llm = _FakeLLM()
        agent = ResearchAgent(llm_service=llm)
        # 有修订意图但没有上传方案正文：不应处理，交回生成/通用路径
        res = asyncio.run(agent._handle_protocol_revise_action("优化一下研究方案"))
        assert res is None
        assert llm.calls == 0

    def test_revise_without_llm_returns_none(self):
        agent = ResearchAgent(llm_service=_FakeLLM(available=False))
        msg = _injected_protocol_message("请优化这份研究方案")
        assert asyncio.run(agent._handle_protocol_revise_action(msg)) is None

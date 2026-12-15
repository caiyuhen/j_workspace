"""
对话窗口研究方案「只给摘要」回归测试（docx 用户反馈 项 2）。

背景
----
用户反馈：在对话窗口页面上直接铺开完整研究方案，篇幅太长，不便阅读。
修复后：对话气泡只展示「标题 + 专科 + 类型 + 章节数 + 章节概览（标题及字数）」，
完整正文改由 data['_deliverable_content'] 随 data 下发，交给 feedback() 落盘
为交付物文件，用户可在「研究方案」模块/交付物列表查看下载。

本测试锁定该契约，防止后续又把整篇方案塞回 reply。
"""

from __future__ import annotations

import asyncio
import sys

sys.path.insert(0, "/home/user/medAg")

from backend.core.agents.research_agent import ResearchAgent
from backend.modules.protocol_generation import service as protocol_service_mod


_LONG_BODY = "本研究采用随机对照设计，纳入受试者共计 240 例。" * 40  # 约 880 字


def _stub_generate(params):
    return {
        "title": "二甲双胍治疗 2 型糖尿病：一项随机对照试验研究方案",
        "specialty": "内分泌科",
        "study_type": "RCT",
        "sections": [
            {"title": "研究背景", "content": _LONG_BODY},
            {"title": "研究方法", "content": _LONG_BODY},
        ],
        "references": ["[1] 示例文献 A", "[2] 示例文献 B"],
        "section_count": 2,
    }


def _run(monkeypatch):
    async def _fake_generate(self, params):
        return _stub_generate(params)

    monkeypatch.setattr(
        protocol_service_mod.ProtocolGenerationService, "generate", _fake_generate
    )
    agent = ResearchAgent()
    return asyncio.run(
        agent._handle_protocol_action(
            "生成研究方案，研究设想：二甲双胍治疗 2 型糖尿病的随机对照试验"
        )
    )


class TestProtocolChatSummary:

    def test_reply_is_summary_not_full_body(self, monkeypatch):
        result = _run(monkeypatch)
        assert result is not None
        reply = result["reply"]
        # 摘要应包含概览信息与章节清单
        assert "章节概览" in reply
        assert "研究背景" in reply and "研究方法" in reply
        # 完整正文不得出现在对话气泡里（长正文会撑爆对话窗口）
        assert _LONG_BODY not in reply

    def test_full_content_preserved_in_data(self, monkeypatch):
        result = _run(monkeypatch)
        full = result["data"].get("_deliverable_content")
        assert isinstance(full, str)
        # 完整正文仍在 data 中，供 feedback() 落盘/质检
        assert _LONG_BODY in full
        assert "## 研究背景" in full
        assert "[1] 示例文献 A" in full

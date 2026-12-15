"""结构化思考块协议：提示词组件 + 切分状态机 + 后端/Agent 接线 回归测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_AGENT_PY = _ROOT / "backend" / "core" / "agents" / "research_agent.py"
_MAIN_PY = _ROOT / "backend" / "main.py"
_LLM_PY = _ROOT / "backend" / "core" / "llm_service.py"


def _read(p) -> str:
    return Path(p).read_text(encoding="utf-8")


# ---------- Task 4：提示词组件 ----------
def test_thinking_protocol_component_is_conditional():
    from backend.core.prompt_assembly import PromptContext, ThinkingProtocolComponent

    comp = ThinkingProtocolComponent()
    off = comp.build(PromptContext(module="general", message="hi"))
    assert off == ""

    on = comp.build(
        PromptContext(
            module="general",
            message="hi",
            include_thinking_protocol=True,
            thinking_facts="- 当前模型：维塔大模型",
        )
    )
    assert "【思考过程】" in on
    assert "【最终回答】" in on
    assert "问题理解" in on and "信息检索" in on and "方案筛选" in on
    assert "逻辑推导" in on and "验证校验" in on
    assert "维塔大模型" in on


def test_thinking_protocol_component_registered_in_pipeline():
    from backend.core.prompt_assembly import PromptAssemblyPipeline

    names = [c.name for c in PromptAssemblyPipeline.DEFAULT_COMPONENTS]
    assert "THINKING_PROTOCOL" in names
    # 追加在最后（质量规约之后）
    assert names[-1] == "THINKING_PROTOCOL"


# ---------- Task 5：research_agent 接线 ----------
def test_research_agent_wires_thinking_protocol_and_real_facts():
    src = _read(_AGENT_PY)
    # 读取请求级开关
    assert '_show_reasoning' in src
    # 注入协议与真实事实（协议只给「不支持原生推理」的通道：维塔走原生推理，不注入）
    assert "include_thinking_protocol=_use_protocol" in src
    assert "_use_protocol = _show_reasoning and not getattr(" in src
    assert "_build_thinking_facts" in src
    assert "_build_pretrace_facts" in src
    # 预处理真实步骤写入 sink
    assert "emit_reasoning(self._build_pretrace_facts(" in src
    # 主回答调用声明「本次要展示思考」（维塔据此开启原生思考，其上游自行切分，
    # 走不到结构化切分分支；非维塔据此启用结构化切分）
    assert "structured_thinking=" in src
    assert "structured_thinking=_show_reasoning" in src
    # 校验真实步骤
    assert "反幻觉自校验" in src


def test_research_agent_imports_emit_reasoning():
    src = _read(_AGENT_PY)
    assert "from backend.core.reasoning_stream import emit_reasoning" in src


# ---------- Task 6：main.py 注入开关 ----------
def test_chat_core_puts_show_reasoning_into_context():
    src = _read(_MAIN_PY)
    assert '_ctx["_show_reasoning"] = bool(getattr(req, "show_reasoning", False))' in src


# ---------- Task 7：切分状态机 ----------
def test_splitter_splits_think_and_answer_in_one_chunk():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    answer_delta, think_delta = sp.feed(
        "【思考过程】\n一、问题理解：X\n【最终回答】\n正文", None
    )
    assert "问题理解" in think_delta
    assert answer_delta == "\n正文"
    assert sp.finish() == ("正文", "")


def test_splitter_handles_marker_split_across_chunks():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    assert sp.feed("先进行分析\n【最终", None) == ("", "")
    answer_delta, think_delta = sp.feed("回答】\n最终答案", None)
    assert think_delta == "先进行分析"
    assert answer_delta == "\n最终答案"
    assert sp.finish() == ("最终答案", "")


def test_splitter_keeps_tail_to_catch_marker_across_chunks():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    long_think = "思" * 200
    answer_delta, think_delta = sp.feed(long_think, None)
    assert answer_delta == ""
    assert len(think_delta) == 200 - 64  # 保留末尾 64 字符待判定
    answer_delta, think_delta = sp.feed("\n【最终回答】\n答案", None)
    assert answer_delta == "\n答案"
    assert sp.finish() == ("答案", "")


def test_splitter_without_marker_falls_back_to_full_text():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    sp.feed("这是没有标记的完整回答", "原生推理A")
    answer, fallback_reasoning = sp.finish()
    assert answer == "这是没有标记的完整回答"
    assert fallback_reasoning == "原生推理A"


def test_splitter_marker_without_answer_falls_back():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    sp.feed("思考内容\n【最终回答】", None)
    answer, _ = sp.finish()
    # 标记后无正文 → 回退为「剥离标记后的完整原文」，绝不返回空
    assert answer.strip() != ""
    assert "【最终回答】" not in answer


def test_create_once_streaming_uses_splitter_when_enabled():
    import asyncio
    from types import SimpleNamespace

    from backend.core.llm_service import LLMService
    from backend.core.reasoning_stream import (
        ReasoningSink, bind_reasoning_sink, reset_reasoning_sink,
    )

    class _Delta:
        def __init__(self, content=None, reasoning_content=None):
            if content is not None:
                self.content = content
            if reasoning_content is not None:
                self.reasoning_content = reasoning_content

    class _Choice:
        def __init__(self, delta, finish_reason=None):
            self.delta = delta
            self.finish_reason = finish_reason

    class _Chunk:
        def __init__(self, choices):
            self.choices = choices

    class _FakeStream:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._chunks:
                raise StopAsyncIteration
            return self._chunks.pop(0)

    svc = LLMService.from_config(
        {
            "id": 1, "name": "测试模型", "provider": "custom",
            "api_key": "sk-test", "base_url": "http://127.0.0.1:1/v1",
            "model": "deepseek-chat", "owned_by": 1,
        }
    )
    stream = _FakeStream([
        _Chunk([_Choice(_Delta(content="【思考过程】\n推理中"))]),
        _Chunk([_Choice(_Delta(content="\n【最终回答】\n答案"))]),
        _Chunk([_Choice(_Delta(), finish_reason="stop")]),
    ])

    class _Completions:
        async def create(self, **kwargs):
            return stream

    svc._client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))

    async def main():
        sink = ReasoningSink()
        token = bind_reasoning_sink(sink)
        try:
            result = await svc._create_once(
                "deepseek-chat", [{"role": "user", "content": "hi"}], 0.3, 100,
                {}, None, 1, structured_thinking=True,
            )
        finally:
            reset_reasoning_sink(token)
        return result, sink.snapshot()

    (content, finish_reason), reasoning = asyncio.run(main())
    assert content == "答案"
    assert finish_reason == "stop"
    assert "推理中" in reasoning
    assert "【最终回答】" not in reasoning

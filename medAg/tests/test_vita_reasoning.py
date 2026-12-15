"""维塔（vita）通道推理过程：上游部署契约 + 后端解析/下发 回归测试。

背景
----
维塔是系统内置默认模型，但当前完全无法展示思考过程：
- 上游 deploy_vl_vllm.py 以 ``enable_thinking=False`` 套用 chat template，模型不产出推理段；
- medAg 维塔分支（``_chat_once`` / ``_stream_once``）走非流式 ``_vita_request``，
  只取正文、绕开了 reasoning sink。
本文件覆盖 Task 1（上游契约）与 Task 2/3（后端解析与下发）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.core.reasoning_stream import (  # noqa: E402
    ReasoningSink,
    bind_reasoning_sink,
    reset_reasoning_sink,
)

_VLLM_DEPLOY = Path("/home/user/trainQwen3VL_3.5/deploy_vl_vllm.py")


def _vita_svc(*, keep_reasoning: bool = False):
    from backend.core.llm_service import LLMService

    return LLMService.from_config(
        {
            "id": "builtin-vita",
            "name": "维塔大模型",
            "provider": "vita",
            "base_url": "http://127.0.0.1:1/generate",
            "model": "",
        },
        keep_reasoning=keep_reasoning,
    )


def _run_with_sink(coro_factory):
    async def main():
        sink = ReasoningSink()
        token = bind_reasoning_sink(sink)
        try:
            result = await coro_factory()
        finally:
            reset_reasoning_sink(token)
        return result, sink.snapshot()

    return asyncio.run(main())


# ---------- Task 1：上游部署契约 ----------
@pytest.mark.skipif(not _VLLM_DEPLOY.exists(), reason="上游部署脚本不在工作区")
def test_upstream_vllm_supports_enable_thinking_and_returns_reasoning():
    src = _VLLM_DEPLOY.read_text(encoding="utf-8")
    # 请求模型新增开关，且默认关闭（向后兼容）
    assert "enable_thinking: bool = False" in src
    # 开关透传到 chat template
    assert "enable_thinking=enable_thinking" in src
    # 思考块切分助手
    assert "def _split_reasoning(" in src
    # 响应回带推理字段
    assert '"reasoning": reasoning,' in src


@pytest.mark.skipif(not _VLLM_DEPLOY.exists(), reason="上游部署脚本不在工作区")
def test_upstream_vllm_generate_supports_streaming():
    """真流式契约：/generate 支持 stream=True 并以 SSE 逐段回吐。"""
    src = _VLLM_DEPLOY.read_text(encoding="utf-8")
    assert "stream: bool = False" in src
    assert "from fastapi.responses import StreamingResponse" in src
    # 增量切分器 + 流式生成器 + SSE 端点分支
    assert "class _ThinkingStreamSplitter:" in src
    assert "async def _generate_stream(" in src
    assert "async def _stream_generate(" in src
    assert 'media_type="text/event-stream"' in src
    assert 'yield _sse(kind, {"text": text})' in src
    assert '"response": answer,' in src


@pytest.mark.skipif(not _VLLM_DEPLOY.exists(), reason="上游部署脚本不在工作区")
def test_upstream_thinking_stream_splitter_keeps_tag_out_of_content():
    """增量到达时 </think> 可能被切成两段，切分器不得把标记碎片当正文下发。"""
    import importlib.util

    deploy_dir = str(_VLLM_DEPLOY.parent)
    if deploy_dir not in sys.path:
        sys.path.insert(0, deploy_dir)
    spec = importlib.util.spec_from_file_location("_dep_vllm_probe", str(_VLLM_DEPLOY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    splitter = mod._ThinkingStreamSplitter(True)
    pieces = []
    for delta in ["推理1", "推理", "2</thi", "nk>正文", "继续"]:
        pieces += splitter.feed(delta)
    pieces += splitter.flush()

    reasoning = "".join(t for k, t in pieces if k == "reasoning")
    content = "".join(t for k, t in pieces if k == "content")
    assert reasoning == "推理1推理2"
    assert content == "正文继续"
    assert "</think>" not in content

    # 未开启思考：无推理段，全部按正文下发
    plain = mod._ThinkingStreamSplitter(False)
    assert plain.feed("纯答案") == [("content", "纯答案")]


# ---------- Task 2：_parse_vita_reasoning ----------
def test_parse_vita_reasoning_reads_explicit_field():
    from backend.core.llm_service import LLMService

    data = {"response": "最终答案", "reasoning": "先分析再回答"}
    assert LLMService._parse_vita_reasoning(data) == "先分析再回答"


def test_parse_vita_reasoning_accepts_think_field_alias():
    from backend.core.llm_service import LLMService

    assert LLMService._parse_vita_reasoning(
        {"response": "答案", "thinking": "思考"}
    ) == "思考"
    assert LLMService._parse_vita_reasoning(
        {"response": "答案", "reasoning_content": "思考2"}
    ) == "思考2"


def test_parse_vita_reasoning_splits_inline_think_block():
    from backend.core.llm_service import LLMService

    # 兼容「上游未分离、整段塞在 response」的旧行为
    data = {"response": "推理过程\n</think>\n\n正式回答"}
    assert LLMService._parse_vita_reasoning(data) == "推理过程"


def test_parse_vita_reasoning_empty_when_absent():
    from backend.core.llm_service import LLMService

    assert LLMService._parse_vita_reasoning({"response": "纯答案"}) == ""
    assert LLMService._parse_vita_reasoning("字符串") == ""
    assert LLMService._parse_vita_reasoning(None) == ""


# ---------- Task 3：维塔分支 emit_reasoning ----------
def test_vita_chat_once_emits_reasoning_and_enables_thinking():
    svc = _vita_svc(keep_reasoning=True)
    assert svc._vita is True
    captured = {}

    async def fake_vita(messages, **kwargs):
        captured.update(kwargs)
        return "最终答案", "推理过程"

    svc._vita_request = fake_vita

    content, reasoning = _run_with_sink(
        lambda: svc._chat_once(
            [{"role": "user", "content": "hi"}], "vita", 0.3, 100,
            structured_thinking=True,
        )
    )
    assert content == "最终答案"
    assert reasoning == "推理过程"
    # 主回答调用（structured_thinking=True）→ 向下游声明开启思考
    assert captured.get("enable_thinking") is True


def test_vita_chat_once_does_not_enable_thinking_for_sub_calls():
    # 即使整段任务开启了「展示思考」（keep_reasoning=True），子调用
    # （自校验/附件压缩等，不传 structured_thinking）也必须走原路径不开思考，
    # 否则慢模型每个子调用都多跑一轮长推理，会把任务预算吃光。
    svc = _vita_svc(keep_reasoning=True)
    captured = {}

    async def fake_vita(messages, **kwargs):
        captured.update(kwargs)
        return "答案", ""

    svc._vita_request = fake_vita

    content, reasoning = _run_with_sink(
        lambda: svc._chat_once(
            [{"role": "user", "content": "hi"}], "vita", 0.3, 100
        )
    )
    assert content == "答案"
    assert reasoning == ""
    assert captured.get("enable_thinking") is False


# ---------- 补充：纯文本早退路径仍满足 (正文, 推理段) 契约 ----------
def test_vita_request_plain_text_fallback_returns_tuple():
    import backend.core.llm_service as mod

    class _Resp:
        text = "推理过程\n</think>\n\n最终答案"

        def raise_for_status(self):
            return None

        def json(self):
            raise ValueError("not json")

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None):
            return _Resp()

    orig = mod.httpx.AsyncClient
    mod.httpx.AsyncClient = lambda *a, **k: _Client()
    try:
        svc = _vita_svc()
        content, reasoning = asyncio.run(
            svc._vita_request([{"role": "user", "content": "hi"}])
        )
    finally:
        mod.httpx.AsyncClient = orig
    assert content == "最终答案"
    assert reasoning == "推理过程"


# ---------- 真流式：_vita_request 增量消费上游 SSE ----------
class _StreamResp:
    def __init__(self, lines, content_type):
        self._lines = lines
        self.headers = {"content-type": content_type}

    def raise_for_status(self):
        return None

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self):
        return "".join(self._lines).encode("utf-8")


class _StreamCtx:
    def __init__(self, resp):
        self._resp = resp

    async def __aenter__(self):
        return self._resp

    async def __aexit__(self, *args):
        return False


class _StreamClient:
    """替身 httpx.AsyncClient：记录 payload 并按预设内容回放。"""

    lines: list = []
    content_type = "text/event-stream; charset=utf-8"
    payload: dict = {}

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def stream(self, method, url, json=None):
        _StreamClient.payload = dict(json or {})
        return _StreamCtx(_StreamResp(_StreamClient.lines, _StreamClient.content_type))

    async def post(self, url, json=None):  # pragma: no cover - 开启思考时必须走流式
        raise AssertionError("enable_thinking=True 时应走流式，而不是整段 POST")


def _with_stream_client(lines, content_type="text/event-stream; charset=utf-8"):
    import backend.core.llm_service as mod

    _StreamClient.lines = lines
    _StreamClient.content_type = content_type
    _StreamClient.payload = {}
    return mod, mod.httpx.AsyncClient


def test_vita_request_streams_reasoning_deltas_into_sink():
    mod, orig = _with_stream_client([
        "event: reasoning", 'data: {"text": "先分析"}', "",
        "event: reasoning", 'data: {"text": "再结论"}', "",
        "event: content", 'data: {"text": "最终"}', "",
        "event: done", 'data: {"response": "最终答案", "reasoning": "先分析再结论"}', "",
    ])
    mod.httpx.AsyncClient = _StreamClient
    try:
        svc = _vita_svc()
        ((content, reasoning), emitted) = _run_with_sink(
            lambda: svc._vita_request(
                [{"role": "user", "content": "hi"}], enable_thinking=True
            )
        )
    finally:
        mod.httpx.AsyncClient = orig

    # 推理段逐段进 sink；返回值不再回带推理段（否则会被重放一遍）
    assert emitted == "先分析再结论"
    assert reasoning == ""
    # 正文以收尾 done 事件为准
    assert content == "最终答案"
    # 向下游声明流式 + 思考
    assert _StreamClient.payload.get("stream") is True
    assert _StreamClient.payload.get("enable_thinking") is True


def test_vita_stream_falls_back_to_json_when_upstream_not_streaming():
    """上游未支持流式（返回 JSON）时必须退化为整段解析，不能丢内容。"""
    mod, orig = _with_stream_client(
        ['{"response": "答案", "reasoning": "推理"}'], content_type="application/json"
    )
    mod.httpx.AsyncClient = _StreamClient
    try:
        svc = _vita_svc()
        ((content, reasoning), emitted) = _run_with_sink(
            lambda: svc._vita_request(
                [{"role": "user", "content": "hi"}], enable_thinking=True
            )
        )
    finally:
        mod.httpx.AsyncClient = orig

    assert content == "答案"
    assert reasoning == ""
    assert emitted == "推理"


def test_vita_request_not_streaming_when_thinking_disabled():
    """未开启思考时保持原契约：整段 POST，payload 不带 stream/enable_thinking。"""
    import backend.core.llm_service as mod

    captured = {}

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"response": "答案"}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None):
            captured.update(json or {})
            return _Resp()

    orig = mod.httpx.AsyncClient
    mod.httpx.AsyncClient = lambda *a, **k: _Client()
    try:
        svc = _vita_svc()
        content, reasoning = asyncio.run(
            svc._vita_request([{"role": "user", "content": "hi"}])
        )
    finally:
        mod.httpx.AsyncClient = orig

    assert content == "答案"
    assert reasoning == ""
    assert "stream" not in captured
    assert "enable_thinking" not in captured

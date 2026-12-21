"""模型「思考过程」（reasoning_content）展示：后端旁路通道 + 前端接线 回归测试。

背景
----
交互聊天原本是「非流式取完整回复 + 前端三点动画」，模型推理链
（``reasoning_content``）被完全丢弃；且交互场景会主动把推理模型降级成
非推理对偶模型（``INTERACTIVE_MODEL_MAP``），连 reasoning 都拿不到。

本次改造引入：
- ``backend/core/reasoning_stream.py``：``ReasoningSink`` + ``ContextVar`` 旁路，
  让 LLM 流式增量里的 reasoning 能被收集；
- ``llm_service``：``keep_reasoning`` 贯通（不做降级）+ ``_create_once`` 在有
  sink 时改走 ``_create_once_streaming``，对外仍返回 ``(正文, finish_reason)``；
- ``main._chat_event_stream``：``show_reasoning=true`` 时绑定 sink，短周期轮询
  增量下发 ``event: reasoning``；
- 前端 ``api.js`` 的 ``chatStream``（SSE 消费）+ ``app.js`` 的可折叠思考面板。

覆盖策略
--------
- 纯函数 / 旁路通道：直接 import 后做行为断言（真实生产代码）。
- LLM 流式捕获：注入假 client，断言 reasoning 与正文分流、finish_reason 保留、
  以及「无 sink 时走原非流式路径（零回归）」。
- SSE 生成器：注入假 ``_chat_core``，断言事件序列与 reasoning 增量内容。
- 前端：``api.js`` / ``app.js`` / ``style.css`` 源码级接线断言（沿用本仓库既有
  ``test_app_wires_*`` 风格；api.js 含 ``async function``，Js2Py 无法加载）。
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.core.reasoning_stream import (  # noqa: E402
    ReasoningSink,
    bind_reasoning_sink,
    current_reasoning_sink,
    emit_reasoning,
    reset_reasoning_sink,
)

_FRONTEND = _ROOT / "frontend"
_APP_JS = _FRONTEND / "js" / "app.js"
_API_JS = _FRONTEND / "js" / "api.js"
_STYLE_CSS = _FRONTEND / "css" / "style.css"
_MAIN_PY = _ROOT / "backend" / "main.py"
_ENGINE_PY = _ROOT / "backend" / "core" / "engine.py"


def _read(path) -> str:
    return Path(path).read_text(encoding="utf-8")


# ============================================================
# 一、ReasoningSink：每请求一个的思考缓冲区
# ============================================================
def test_sink_read_new_returns_only_increment():
    sink = ReasoningSink()
    assert sink.is_empty() is True
    assert sink.read_new() == ""

    sink.emit("思考")
    assert sink.is_empty() is False
    assert sink.read_new() == "思考"
    # 消费过的不再重复吐出
    assert sink.read_new() == ""

    sink.emit("过程")
    sink.emit("继续")
    assert sink.read_new() == "过程继续"


def test_sink_snapshot_is_full_and_does_not_move_cursor():
    sink = ReasoningSink()
    sink.emit("abc")
    assert sink.read_new() == "abc"
    sink.emit("def")
    assert sink.snapshot() == "abcdef"
    assert sink.snapshot() == "abcdef"
    # 快照不影响游标：增量仍是未消费的尾部
    assert sink.read_new() == "def"


def test_sink_ignores_empty_and_none():
    sink = ReasoningSink()
    sink.emit("")
    sink.emit(None)
    assert sink.is_empty() is True
    assert sink.read_new() == ""


def test_sink_truncates_oldest_and_keeps_cursor_aligned():
    sink = ReasoningSink(max_chars=10)
    sink.emit("0123456789")
    assert sink.read_new() == "0123456789"

    # 溢出 5 个字符：丢弃最早的 5 个，游标同步前移，绝不重放旧内容
    sink.emit("ABCDE")
    assert sink.read_new() == "ABCDE"
    assert sink.snapshot() == "56789ABCDE"
    assert sink.read_new() == ""


def test_sink_truncation_when_consumer_is_slow_never_replays():
    sink = ReasoningSink(max_chars=10)
    sink.emit("0123456789")   # 尚未消费
    sink.emit("AB")           # 溢出 2：'0','1' 被丢弃
    # 消费者只应看到未被丢弃的剩余内容（游标按删除量前移）
    assert sink.read_new() == "23456789AB"


def test_sink_zero_limit_means_unbounded():
    sink = ReasoningSink(max_chars=0)
    sink.emit("x" * 50000)
    assert len(sink.snapshot()) == 50000


# ============================================================
# 二、ContextVar 绑定：未绑定零影响；绑定时机决定子任务可见性
# ============================================================
def test_emit_reasoning_is_noop_without_sink():
    assert current_reasoning_sink() is None
    emit_reasoning("无人接收")  # 不应抛异常
    assert current_reasoning_sink() is None


def test_bind_then_reset_controls_delivery():
    sink = ReasoningSink()
    token = bind_reasoning_sink(sink)
    try:
        assert current_reasoning_sink() is sink
        emit_reasoning("甲")
        assert sink.read_new() == "甲"
    finally:
        reset_reasoning_sink(token)

    assert current_reasoning_sink() is None
    emit_reasoning("乙")  # 已解绑 → no-op
    assert sink.read_new() == ""


def test_sink_is_visible_inside_created_task():
    """绑定必须先于 create_task：子任务复制 context 后才看得到同一个 sink。"""

    async def main():
        sink = ReasoningSink()
        token = bind_reasoning_sink(sink)
        try:
            async def worker():
                emit_reasoning("任务内思考")

            await asyncio.create_task(worker())
        finally:
            reset_reasoning_sink(token)
        return sink.snapshot()

    assert asyncio.run(main()) == "任务内思考"


def test_sink_not_visible_if_bound_after_task_creation():
    """绑定晚于 create_task → 子任务看不到 sink（旁路只影响绑定之后发起的调用）。"""

    async def main():
        sink = ReasoningSink()

        async def worker():
            emit_reasoning("不应到达")
            await asyncio.sleep(0)

        task = asyncio.create_task(worker())  # 复制了「未绑定」的 context
        token = bind_reasoning_sink(sink)
        try:
            await task
        finally:
            reset_reasoning_sink(token)
        return sink.snapshot()

    assert asyncio.run(main()) == ""


# ============================================================
# 三、_extract_reasoning_delta：兼容不同实现的字段名
# ============================================================
def test_extract_reasoning_delta_variants():
    from backend.core.llm_service import _extract_reasoning_delta

    assert _extract_reasoning_delta(None) == ""
    assert _extract_reasoning_delta(SimpleNamespace(reasoning_content="A")) == "A"
    assert _extract_reasoning_delta(SimpleNamespace(reasoning="B")) == "B"
    assert _extract_reasoning_delta(
        SimpleNamespace(model_extra={"reasoning_content": "C"})
    ) == "C"
    assert _extract_reasoning_delta(
        SimpleNamespace(model_extra={"reasoning": "D"})
    ) == "D"
    # reasoning_content 优先于 reasoning
    assert _extract_reasoning_delta(
        SimpleNamespace(reasoning_content="主", reasoning="次")
    ) == "主"
    # 空串 / 非字符串 / 无字段 → 空串
    assert _extract_reasoning_delta(SimpleNamespace(reasoning_content="")) == ""
    assert _extract_reasoning_delta(SimpleNamespace(reasoning_content=123)) == ""
    assert _extract_reasoning_delta(SimpleNamespace()) == ""


# ============================================================
# 四、LLMService：keep_reasoning 跳过交互降级
# ============================================================
def _cfg(model: str) -> dict:
    return {
        "id": 1,
        "name": "测试模型",
        "provider": "custom",
        "api_key": "sk-test",
        "base_url": "http://127.0.0.1:1/v1",
        "model": model,
        "owned_by": 1,
    }


def test_interactive_downgrade_happens_by_default():
    from backend.core.llm_service import LLMService

    svc = LLMService.from_config(_cfg("deepseek-reasoner"), interactive=True)
    assert svc.default_model == "deepseek-chat"
    # 非推理模型不受影响
    assert LLMService.from_config(_cfg("gpt-4o"), interactive=True).default_model == "gpt-4o"


def test_keep_reasoning_skips_interactive_downgrade():
    from backend.core.llm_service import LLMService

    svc = LLMService.from_config(
        _cfg("deepseek-reasoner"), interactive=True, keep_reasoning=True
    )
    assert svc.default_model == "deepseek-reasoner"
    assert svc._keep_reasoning is True


# ============================================================
# 五、流式捕获：reasoning 与正文分流，契约不变
# ============================================================
class _Delta:
    def __init__(self, content=None, reasoning_content=None, reasoning=None,
                 model_extra=None):
        if content is not None:
            self.content = content
        if reasoning_content is not None:
            self.reasoning_content = reasoning_content
        if reasoning is not None:
            self.reasoning = reasoning
        if model_extra is not None:
            self.model_extra = model_extra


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


def _client_returning(payload, captured):
    """把 create 换成「记录 kwargs → 返回 payload」的异步桩。"""

    class _Completions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return payload

    return SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))


def _run_with_sink(coro_factory):
    """在绑定了 sink 的上下文里跑协程，返回 (结果, snapshot)。"""
    async def main():
        sink = ReasoningSink()
        token = bind_reasoning_sink(sink)
        try:
            result = await coro_factory()
        finally:
            reset_reasoning_sink(token)
        return result, sink.snapshot()

    return asyncio.run(main())


def test_create_once_streaming_splits_reasoning_from_content():
    from backend.core.llm_service import LLMService

    svc = LLMService.from_config(_cfg("deepseek-chat"))
    captured = {}
    stream = _FakeStream([
        _Chunk([_Choice(_Delta(reasoning_content="想第一步"))]),
        _Chunk([_Choice(_Delta(reasoning="再想一步"))]),
        _Chunk([_Choice(_Delta(content="正"))]),
        _Chunk([_Choice(_Delta(content="文"), finish_reason="stop")]),
    ])
    svc._client = _client_returning(stream, captured)

    (content, finish_reason), reasoning = _run_with_sink(
        lambda: svc._create_once(
            "deepseek-chat", [{"role": "user", "content": "hi"}], 0.3, 100, {}, None, 1
        )
    )

    assert content == "正文"
    assert finish_reason == "stop"
    assert reasoning == "想第一步再想一步"
    # 走的是流式分支
    assert captured.get("stream") is True
    assert captured.get("model") == "deepseek-chat"


def test_create_once_uses_nonstream_when_no_sink():
    """未绑定 sink（未开启展示思考）→ 仍走原非流式路径，链路零回归。"""
    from backend.core.llm_service import LLMService

    svc = LLMService.from_config(_cfg("deepseek-chat"))
    captured = {}
    response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=" 答案 "),
                finish_reason="stop",
            )
        ]
    )
    svc._client = _client_returning(response, captured)

    async def call():
        return await svc._create_once(
            "deepseek-chat", [{"role": "user", "content": "hi"}], 0.3, 100, {}, None, 1
        )

    content, finish_reason = asyncio.run(call())
    assert content == "答案"
    assert finish_reason == "stop"
    assert "stream" not in captured


# ============================================================
# 六、SSE 生成器：事件序列 + reasoning 增量下发
# ============================================================
def test_chat_event_stream_emits_reasoning_events(monkeypatch):
    import backend.main as main

    async def fake_core(req, user):
        emit_reasoning("第一段")
        await asyncio.sleep(0.05)
        emit_reasoning("第二段")
        return {"reply": "答案", "module": "general"}

    # SSE 路径由 _start_chat_run 创建「与连接解耦」的任务，任务体是
    # _chat_core_detached（自持 DB 会话）而非 _chat_core，故在此打桩前者。
    monkeypatch.setattr(main, "_chat_core_detached", fake_core)

    async def collect():
        req = SimpleNamespace(show_reasoning=True, conversation_id=None)
        return [frame async for frame in main._chat_event_stream(req, None, None)]

    frames = asyncio.run(collect())
    events = [f.split("\n", 1)[0] for f in frames]
    assert events[0] == "event: start"
    assert events[-1] == "event: done"
    assert "event: result" in events

    reasoning = "".join(
        json.loads(f.split("data: ", 1)[1].split("\n")[0])["text"]
        for f in frames
        if f.startswith("event: reasoning")
    )
    assert reasoning == "第一段第二段"

    result_frames = [f for f in frames if f.startswith("event: result")]
    assert len(result_frames) == 1
    payload = json.loads(result_frames[0].split("data: ", 1)[1].split("\n")[0])
    assert payload == {"reply": "答案", "module": "general"}


def test_chat_event_stream_skips_reasoning_when_disabled(monkeypatch):
    """未开启 show_reasoning → 不绑定 sink，emit_reasoning 为 no-op，无 reasoning 事件。"""
    import backend.main as main

    async def fake_core(req, user):
        emit_reasoning("不应下发")
        await asyncio.sleep(0.05)
        return {"reply": "答案"}

    monkeypatch.setattr(main, "_chat_core_detached", fake_core)

    async def collect():
        req = SimpleNamespace(show_reasoning=False, conversation_id=None)
        return [frame async for frame in main._chat_event_stream(req, None, None)]

    frames = asyncio.run(collect())
    assert not any(f.startswith("event: reasoning") for f in frames)
    assert any(f.startswith("event: result") for f in frames)


def test_chat_event_stream_reports_error_as_event(monkeypatch):
    """处理异常也以事件形式告知，不静默断流。"""
    import backend.main as main

    async def boom(req, user):
        raise RuntimeError("模型炸了")

    monkeypatch.setattr(main, "_chat_core_detached", boom)

    async def collect():
        req = SimpleNamespace(show_reasoning=True, conversation_id=None)
        return [frame async for frame in main._chat_event_stream(req, None, None)]

    frames = asyncio.run(collect())
    events = [f.split("\n", 1)[0] for f in frames]
    assert "event: error" in events
    assert events[-1] == "event: done"


# ============================================================
# 七、后端接线：绑定时机、show_reasoning 贯通
# ============================================================
def test_backend_binds_sink_before_create_task_and_wires_keep_reasoning():
    main_src = _read(_MAIN_PY)
    assert "show_reasoning: Optional[bool] = False" in main_src
    assert "_REASONING_POLL_SECONDS = 0.3" in main_src
    assert "_CHAT_PROGRESS_SECONDS = 10.0" in main_src

    # 任务/连接解耦后，sink 绑定与任务创建都在 _start_chat_run 内；
    # 任务体是自持 DB 会话的 _chat_core_detached。
    i_bind = main_src.index(
        "token = bind_reasoning_sink(reasoning_sink) if reasoning_sink is not None else None"
    )
    i_task = main_src.index("task = asyncio.create_task(_chat_core_detached(req, user))")
    assert i_bind < i_task, "sink 必须在 create_task 之前绑定"
    # 绑定后立刻在 finally 里 reset，避免污染同 context 的后续调用
    assert "reset_reasoning_sink(token)" in main_src
    # reasoning 增量事件
    assert 'yield "event: reasoning\\ndata: " + json.dumps(' in main_src
    # 引擎侧 keep_reasoning 跟随 show_reasoning
    assert 'keep_reasoning=bool(getattr(req, "show_reasoning", False))' in main_src


def test_backend_engine_threads_keep_reasoning():
    engine_src = _read(_ENGINE_PY)
    assert "keep_reasoning: bool = False" in engine_src
    assert "model_id, self.user_id, interactive, keep_reasoning" in engine_src
    assert "config, interactive=interactive, keep_reasoning=keep_reasoning" in engine_src
    assert "resolve_active_config(user_id),\n            interactive=interactive,\n            keep_reasoning=keep_reasoning," in engine_src


# ============================================================
# 八、前端接线：SSE 消费 + 可折叠思考面板
# ============================================================
def test_api_js_exposes_streaming_chat_with_reasoning():
    api = _read(_API_JS)
    assert "async function chatStream(" in api
    # 请求级开关跟随「显示思考」UI 开关（默认 true）
    assert "show_reasoning: _showReasoning," in api
    assert "stream: true," in api
    # 帧解析：切帧 + 事件分发 + 退化解析
    for fn in ("_consumeSSEBuffer", "_dispatchSSEFrame", "_parseSSEText"):
        assert ("function %s(" % fn) in api
    assert 'indexOf("\\n\\n")' in api
    assert 'evt === "reasoning"' in api
    assert "handlers.onReasoning(payload.text)" in api
    # abort（停止按钮 / 软熔断）统一归一为 canceled，供上层区分
    assert "ce.canceled = true;" in api
    assert "ce2.canceled = true;" in api
    # 对外导出
    assert "chatStream: chatStream," in api


def test_app_js_streams_chat_and_renders_collapsible_think_panel():
    app = _read(_APP_JS)
    # 旧的非流式调用已全部替换为流式
    assert "ApiClient.chatStream(" in app
    assert "ApiClient.chat(" not in app
    # 面板：创建 / 展开折叠 / 完成态
    assert "function createThinkPanel(" in app
    assert "function setThinkPanelExpanded(" in app
    assert "function finalizeThinkPanel(" in app
    assert 'class="think-panel__title"' in app
    assert "已深度思考（用时 " in app
    # 生成中实时追加 + 自动滚动
    assert "onReasoning: function (chunk)" in app
    assert "ensureThinkPanelStarted" in app
    assert "bodyEl.scrollTop = bodyEl.scrollHeight;" in app
    # 无 reasoning 时回退：三点动画仍在
    assert '<div class="typing-indicator"><span></span><span></span><span></span></div>' in app
    # 完成后把折叠面板挂回最终气泡顶部
    assert "aiBubble.insertBefore(thinkNode, aiBubble.firstChild);" in app
    # 无障碍：面板为 aria-live，头部按钮同步 aria-expanded
    assert 'panel.setAttribute("aria-live", "polite");' in app
    assert 'header.setAttribute("aria-expanded", expanded ? "true" : "false");' in app


def test_think_panel_css_contract():
    css = _read(_STYLE_CSS)
    for sel in (
        ".think-panel {",
        ".think-panel__header {",
        ".think-panel__caret",
        '.think-panel[data-expanded="true"] .think-panel__caret',
        '.think-panel[data-expanded="false"] .think-panel__body',
        ".think-panel__text {",
    ):
        assert sel in css, "缺少思考面板样式：" + sel
    # 展开/折叠用 max-height 过渡（不用 display:none），并响应减少动效偏好
    assert "max-height: 0;" in css
    assert "transition: max-height" in css
    assert "@media (prefers-reduced-motion: reduce)" in css


def test_think_panel_uses_only_theme_tokens():
    """颜色/圆角/间距只用主题变量，天然兼容深浅色（双主题令牌契约）。"""
    css = _read(_STYLE_CSS)
    start = css.index("/* 思考过程面板")
    block = css[start:css.index("/* 聊天输入区 */", start)]
    for token in ("var(--border-color)", "var(--bg-card)", "var(--text-secondary)",
                  "var(--radius-md)", "var(--space-sm)"):
        assert token in block
    # 面板不得引入 position:fixed 这类脱离文档流的定位
    assert "position: fixed" not in block
    assert "display: none" not in block

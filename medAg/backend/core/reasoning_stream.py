"""推理过程（reasoning）流式旁路通道

背景：交互场景下推理模型会在流式增量里回带 ``reasoning_content``（思考链），
但主链路是「非流式取完整回复 + 前端三点动画」，思考内容完全被丢弃，用户在长达
数分钟的推理期间看不到任何过程反馈。

本模块用 ``ContextVar`` 承载「每请求一个思考 sink」：

- SSE 层在拉起 ``_chat_core`` 任务前 ``bind_reasoning_sink(sink)``；
- LLM 调用在「流式捕获模式」下把 ``delta.reasoning_content`` 实时 ``emit`` 进 sink，
  同时照常累积正文，对外仍返回 ``(正文, finish_reason)``，契约不变；
- SSE 层轮询 ``read_new()`` 增量下发 ``event: reasoning``。

Fail-Safe：未绑定 sink 时 ``emit_reasoning`` 是纯 no-op，既有链路零影响。
"""
from __future__ import annotations

import threading
from contextvars import ContextVar
from typing import Any, Dict, Optional

# 单个请求内思考文本总长上限：超出后丢弃最早的片段（保留最新思考，避免超长
# 思考链把内存与前端 DOM 拖垮）。0 表示不限制。
DEFAULT_MAX_CHARS = 20000


class ReasoningSink:
    """每请求一个的思考缓冲区。

    读取方（SSE 层）与写入方（LLM 流式捕获）在同一个事件循环里协作，
    但仍加锁保证「跨线程（如 SDK 内部线程池回调）也安全」。
    """

    def __init__(self, max_chars: int = DEFAULT_MAX_CHARS) -> None:
        self.max_chars = max(0, int(max_chars))
        self._buf = ""
        self._cursor = 0  # 已被 read_new 消费到的位置（相对 _buf）
        self._lock = threading.Lock()

    def emit(self, text: str) -> None:
        """写入一段思考增量。空串/None 直接忽略。"""
        if not text:
            return
        with self._lock:
            self._buf += text
            if self.max_chars and len(self._buf) > self.max_chars:
                # 丢弃最早的思考，同时同步前移游标，保证 read_new 不重复吐旧内容
                drop = len(self._buf) - self.max_chars
                self._buf = self._buf[drop:]
                self._cursor = max(0, self._cursor - drop)

    def read_new(self) -> str:
        """返回自上次 read_new 以来新增的文本（增量），无新增时返回空串。"""
        with self._lock:
            if self._cursor >= len(self._buf):
                return ""
            out = self._buf[self._cursor:]
            self._cursor = len(self._buf)
            return out

    def snapshot(self) -> str:
        """返回当前缓冲区全量文本（只读，不影响游标）。"""
        with self._lock:
            return self._buf

    def is_empty(self) -> bool:
        with self._lock:
            return not self._buf


_current_sink: ContextVar[Optional[ReasoningSink]] = ContextVar(
    "medag_reasoning_sink", default=None
)


def bind_reasoning_sink(sink: Optional[ReasoningSink]):
    """把 sink 绑到当前 context，返回 token，供 reset 还原。

    必须在 ``asyncio.create_task`` 之前绑定：子任务会复制当前 context，
    之后在任务内发起的 LLM 调用才能看到同一个 sink。
    """
    return _current_sink.set(sink)


def reset_reasoning_sink(token) -> None:
    """还原到 bind 之前的 sink（token 由 bind_reasoning_sink 返回）。"""
    try:
        _current_sink.reset(token)
    except Exception:
        # token 跨 context 使用等边缘情况：静默忽略，不影响主流程
        pass


def current_reasoning_sink() -> Optional[ReasoningSink]:
    """取当前 context 绑定的 sink；未绑定时返回 None。"""
    return _current_sink.get()


def emit_reasoning(text: str) -> None:
    """把一段思考增量写入当前请求的 sink；未绑定时为 no-op。"""
    sink = _current_sink.get()
    if sink is not None:
        sink.emit(text)


# ====== 正文（content）流式旁路通道 ======
# 与 reasoning 同构：LLM 流式分支把「正文增量」写入 content sink，SSE 层用
# 短周期轮询 read_new() 增量下发 event: content，气泡正文随生成逐段出现，
# 而不是等整段生成结束才随 result 一次性渲染。未绑定时 emit_content 为
# 纯 no-op，既有链路零影响。ReasoningSink 本身是与语义无关的增量文本缓冲，
# 复用它承载正文不做任何额外改动。
_current_content_sink: ContextVar[Optional[ReasoningSink]] = ContextVar(
    "medag_content_sink", default=None
)


def bind_content_sink(sink: Optional[ReasoningSink]):
    """把 content sink 绑到当前 context，返回 token，供 reset 还原。

    与 bind_reasoning_sink 同理，必须在 ``asyncio.create_task`` 之前绑定。
    """
    return _current_content_sink.set(sink)


def reset_content_sink(token) -> None:
    """还原到 bind 之前的 content sink（token 由 bind_content_sink 返回）。"""
    try:
        _current_content_sink.reset(token)
    except Exception:
        pass


def current_content_sink() -> Optional[ReasoningSink]:
    """取当前 context 绑定的 content sink；未绑定时返回 None。"""
    return _current_content_sink.get()


def emit_content(text: str) -> None:
    """把一段正文增量写入当前请求的 sink；未绑定时为 no-op。"""
    sink = _current_content_sink.get()
    if sink is not None:
        sink.emit(text)


# ====== 交付物「章节进度」旁路通道 ======
# 与 reasoning / content 同构的 ContextVar 旁路，但承载的是**结构化进度快照**
# 而非增量文本：对话内跑「逐章长文生成」（研究方案 / SAP / CSR 等）时，生成器
# 把章节清单与每章状态写入 progress sink，SSE 层按「版本号」轮询增量下发
# ``event: progress``（携带 deliverable 快照），前端据此渲染章节级进度卡片。
# 未绑定时 emit_progress 是纯 no-op，非对话链路（模块端点）零影响。
class ProgressSink:
    """每请求一个的交付物进度快照缓冲（写入方为生成器，读取方为 SSE 层）。

    写入的事件契约（由 ``emit_progress`` 传入的 dict 的 ``type`` 决定）：
      - ``plan``    ：``{"chapters": [{"id","title"}, ...]}``，重置整份章节清单；
      - ``chapter`` ：``{"id", "status": pending|running|done|degraded|failed,
                        "source"?: str}``，更新单章状态；
      - ``phase``   ：``{"phase": str}``，标注当前阶段（如 generating / supplement）。
    读取方用 ``read_new()`` 拿到「自上次读取后变化过」的完整快照，无变化返回 None。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: Dict[str, Any] = {}
        self._version = 0
        self._seen = 0

    def emit(self, event: Dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        typ = event.get("type")
        with self._lock:
            if typ == "plan":
                chapters = event.get("chapters") or []
                self._state = {
                    "phase": "generating",
                    "total": len(chapters),
                    "done": 0,
                    "failed": 0,
                    "chapters": [
                        {
                            "id": str(c.get("id") or ""),
                            "title": str(c.get("title") or ""),
                            "status": "pending",
                        }
                        for c in chapters if isinstance(c, dict)
                    ],
                }
            elif typ == "chapter":
                cid = str(event.get("id") or "")
                status = str(event.get("status") or "")
                for ch in self._state.get("chapters", []):
                    if ch.get("id") == cid:
                        ch["status"] = status
                        src = event.get("source")
                        if src:
                            ch["source"] = str(src)
                        break
                self._recount_locked()
            elif typ == "phase":
                phase = event.get("phase")
                if phase:
                    self._state["phase"] = str(phase)
            else:
                return
            self._version += 1

    def _recount_locked(self) -> None:
        chapters = self._state.get("chapters", [])
        self._state["done"] = sum(
            1 for c in chapters if c.get("status") in ("done", "degraded")
        )
        self._state["failed"] = sum(
            1 for c in chapters if c.get("status") == "failed"
        )

    def read_new(self) -> Optional[Dict[str, Any]]:
        """返回自上次读取后变化的完整快照副本；无变化返回 None。"""
        with self._lock:
            if self._version <= self._seen:
                return None
            self._seen = self._version
            snapshot = dict(self._state)
            snapshot["chapters"] = [dict(c) for c in self._state.get("chapters", [])]
            return snapshot

    def snapshot(self) -> Optional[Dict[str, Any]]:
        """返回当前完整快照副本，且**不推进读取游标**；无数据返回 None。

        供断线重连全量回放用：重连时先发这份快照让前端覆盖重建，再继续走
        ``read_new()`` 增量（随后需按需 ``read_new()`` 一次把游标推到末尾，
        避免重复下发）。
        """
        with self._lock:
            if not self._state:
                return None
            snapshot = dict(self._state)
            snapshot["chapters"] = [dict(c) for c in self._state.get("chapters", [])]
            return snapshot

    def is_empty(self) -> bool:
        with self._lock:
            return not self._state


_current_progress_sink: ContextVar[Optional[ProgressSink]] = ContextVar(
    "medag_progress_sink", default=None
)


def bind_progress_sink(sink: Optional[ProgressSink]):
    """把 progress sink 绑到当前 context，返回 token，供 reset 还原。

    与其它 sink 同理，必须在 ``asyncio.create_task`` 之前绑定。
    """
    return _current_progress_sink.set(sink)


def reset_progress_sink(token) -> None:
    """还原到 bind 之前的 progress sink（token 由 bind_progress_sink 返回）。"""
    try:
        _current_progress_sink.reset(token)
    except Exception:
        pass


def current_progress_sink() -> Optional[ProgressSink]:
    """取当前 context 绑定的 progress sink；未绑定时返回 None。"""
    return _current_progress_sink.get()


def emit_progress(event: Dict[str, Any]) -> None:
    """把一条进度事件写入当前请求的 sink；未绑定时为 no-op。"""
    sink = _current_progress_sink.get()
    if sink is not None:
        try:
            sink.emit(event)
        except Exception:
            # 进度上报绝不影响主生成流程
            pass

"""
统一任务入口与入口适配层（Unified Task Entry）

参考 Hermes Agent Runtime 图1「Hermes 从哪里接收任务」：
不同入口（CLI / Gateway / ACP / API / Batch）只是不同的门；进门以后，
走进的是同一个 Agent 核心。共享的不是界面，而是运行时（会话 + 工具 + 记忆）。

本模块提供：
- ``TaskRequest``：标准化任务请求（所有入口的协议差异在此收敛）
- ``EntryAdapter``：入口适配器基类，各入口实现 ``adapt(raw) -> TaskRequest``
- ``UnifiedTaskEntry``：统一入口，执行 请求适配 → 会话创建 → 上下文绑定 → 委托 Agent 核心
- ``ResultReturnLayer``：结果返回层，状态回传 → 输出封装 → 返回原表面

新增一个入口只需：实现 ``EntryAdapter`` 子类 + 调用 ``UnifiedTaskEntry.submit``，
不改动 Agent 核心（对应图1设计亮点：「新增加入口更多是在补协议适配和会话桥接，
而不是重写一套 Agent」）。
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.core.request_context import bind_user_id, reset_user_id

logger = logging.getLogger(__name__)
# root logger 默认 WARNING 且在 fresh process 中无 handler，导致本模块 INFO 日志
# 被丢弃。参考 structured_log 的做法，为本模块挂一个 StreamHandler，保证
# task_entry.submit 等关键 INFO 日志在 docker logs 中可见（对应验收点 AC-1）。
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(_h)
logger.setLevel(logging.INFO)


# ======================================================================
# 标准化任务请求
# ======================================================================


@dataclass
class TaskRequest:
    """所有入口收敛后的标准化任务请求。

    字段与 ``ChatRequest`` 对齐，外加 ``entry_kind`` 标识来源入口。
    """

    message: str
    module: str = "general"
    context: Optional[Dict[str, Any]] = None
    conversation_id: Optional[int] = None
    model_id: Optional[str] = None
    user_id: Optional[int] = None
    attachments: Optional[List[Dict[str, Any]]] = None
    entry_kind: str = "http"  # http | websocket | cli | batch | gateway | acp
    trace_id: str = ""

    def to_chat_request_dict(self) -> Dict[str, Any]:
        """转换为 ChatRequest 兼容的 dict（供 HookLoopEngine 使用）。"""
        return {
            "message": self.message,
            "module": self.module,
            "context": self.context or {},
            "model_id": self.model_id,
            "conversation_id": self.conversation_id,
            "attachments": self.attachments,
        }


# ======================================================================
# 入口适配器
# ======================================================================


class EntryAdapter:
    """入口适配器基类。

    各入口实现 ``adapt(raw)`` 把自身协议的请求转换为标准化 ``TaskRequest``。
    新增入口只需新增一个子类，无需改动 ``UnifiedTaskEntry``。
    """

    entry_kind: str = "http"

    def adapt(self, raw: Any) -> TaskRequest:
        raise NotImplementedError

    @staticmethod
    def _ensure_trace_id(trace_id: Optional[str]) -> str:
        return str(trace_id).strip() if trace_id else uuid.uuid4().hex[:12]


class HttpChatAdapter(EntryAdapter):
    """HTTP ``/api/v1/chat`` 入口适配器。"""

    entry_kind = "http"

    def adapt(self, raw: Any) -> TaskRequest:
        # raw 为 ChatRequest 实例或兼容 dict
        if isinstance(raw, dict):
            message = raw.get("message", "")
            module = (raw.get("module") or "general").strip().lower()
            context = raw.get("context") or {}
            conversation_id = raw.get("conversation_id")
            model_id = raw.get("model_id")
            user_id = raw.get("user_id")
            attachments = raw.get("attachments")
            trace_id = (context or {}).get("trace_id") or (context or {}).get("request_id")
        else:
            message = getattr(raw, "message", "") or ""
            module = (getattr(raw, "module", None) or "general").strip().lower()
            context = getattr(raw, "context", None) or {}
            conversation_id = getattr(raw, "conversation_id", None)
            model_id = getattr(raw, "model_id", None)
            user_id = getattr(raw, "user_id", None)
            attachments = getattr(raw, "attachments", None)
            trace_id = None
            if isinstance(context, dict):
                trace_id = context.get("trace_id") or context.get("request_id")

        return TaskRequest(
            message=message,
            module=module,
            context=context,
            conversation_id=conversation_id,
            model_id=model_id,
            user_id=user_id,
            attachments=attachments,
            entry_kind=self.entry_kind,
            trace_id=self._ensure_trace_id(trace_id),
        )


class WebSocketAdapter(EntryAdapter):
    """WebSocket ``/api/v1/ws`` 入口适配器。"""

    entry_kind = "websocket"

    def adapt(self, raw: Any) -> TaskRequest:
        # raw 为 dict（WS 消息体）
        if not isinstance(raw, dict):
            raw = {"message": str(raw)}
        message = raw.get("message", "")
        module = (raw.get("module") or "general").strip().lower()
        context = raw.get("context") or {}
        conversation_id = raw.get("conversation_id")
        model_id = raw.get("model_id")
        user_id = raw.get("user_id")
        attachments = raw.get("attachments")
        trace_id = (context or {}).get("trace_id") or raw.get("trace_id")
        return TaskRequest(
            message=message,
            module=module,
            context=context,
            conversation_id=conversation_id,
            model_id=model_id,
            user_id=user_id,
            attachments=attachments,
            entry_kind=self.entry_kind,
            trace_id=self._ensure_trace_id(trace_id),
        )


class CliAdapter(EntryAdapter):
    """CLI 入口适配器。"""

    entry_kind = "cli"

    def adapt(self, raw: Any) -> TaskRequest:
        if isinstance(raw, dict):
            message = raw.get("message", "")
            module = (raw.get("module") or "general").strip().lower()
            context = raw.get("context") or {}
            user_id = raw.get("user_id")
            model_id = raw.get("model_id")
            trace_id = raw.get("trace_id")
        else:
            # raw 为字符串（直接传问题）
            message = str(raw)
            module = "general"
            context = {}
            user_id = None
            model_id = None
            trace_id = None
        return TaskRequest(
            message=message,
            module=module,
            context=context,
            user_id=user_id,
            model_id=model_id,
            entry_kind=self.entry_kind,
            trace_id=self._ensure_trace_id(trace_id),
        )


class BatchAdapter(EntryAdapter):
    """Batch Runner 入口适配器。"""

    entry_kind = "batch"

    def adapt(self, raw: Any) -> TaskRequest:
        if not isinstance(raw, dict):
            raw = {"message": str(raw)}
        message = raw.get("message", "")
        module = (raw.get("module") or "general").strip().lower()
        context = raw.get("context") or {}
        user_id = raw.get("user_id")
        model_id = raw.get("model_id")
        trace_id = raw.get("trace_id")
        return TaskRequest(
            message=message,
            module=module,
            context=context,
            user_id=user_id,
            model_id=model_id,
            entry_kind=self.entry_kind,
            trace_id=self._ensure_trace_id(trace_id),
        )


# 适配器注册表：entry_kind -> adapter 实例
_ADAPTERS: Dict[str, EntryAdapter] = {
    "http": HttpChatAdapter(),
    "websocket": WebSocketAdapter(),
    "cli": CliAdapter(),
    "batch": BatchAdapter(),
}


def get_adapter(entry_kind: str) -> EntryAdapter:
    """按入口类型取适配器；未知类型回退到 HttpChatAdapter。"""
    return _ADAPTERS.get(entry_kind, _ADAPTERS["http"])


def register_adapter(entry_kind: str, adapter: EntryAdapter) -> None:
    """注册新入口的适配器（扩展点）。"""
    _ADAPTERS[entry_kind] = adapter


# ======================================================================
# 统一任务入口
# ======================================================================


class UnifiedTaskEntry:
    """统一任务入口。

    执行流程（对应图1）：
      请求适配 → 会话创建 → 上下文绑定 → 委托 Agent 核心

    所有入口都经此流入同一个 ``HookLoopEngine``，保证「表面不同，核心不分叉」。
    """

    def __init__(self, entry_kind: str = "http"):
        self.entry_kind = entry_kind
        self.adapter = get_adapter(entry_kind)

    async def submit(
        self,
        task_raw: Any,
        *,
        user_id: Optional[int] = None,
        scope_user_id: Optional[int] = None,
        active_scope_id: Optional[int] = None,
        owner_user_id: Optional[int] = None,
        trace_id: Optional[str] = None,
        extra_context: Optional[Dict[str, Any]] = None,
        interactive: bool = True,
        engine: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """提交任务到统一入口。

        :param task_raw: 入口原始请求（ChatRequest / dict / str 等）
        :param user_id: 当前用户 id（用于 bind_user_id）
        :param scope_user_id: 可见范围用户 id（注入 context）
        :param active_scope_id: 活跃作用域 id
        :param owner_user_id: 新建数据归属用户 id
        :param trace_id: 追踪 id（不传则自动生成）
        :param extra_context: 额外注入 context 的键值
        :param interactive: 是否交互场景（影响模型选择，见 HookLoopEngine）
        :param engine: 可选，已构造好的 HookLoopEngine（如入口层为附件注入预先创建的）；
                       传入则复用，避免重复解析模型与注册 Agent
        :return: {reply, module, suggestions, data, trace_id}
        """
        # ---------- 1. 请求适配 ----------
        task = self.adapter.adapt(task_raw)
        if trace_id and not task.trace_id:
            task.trace_id = trace_id
        if not task.trace_id:
            task.trace_id = uuid.uuid4().hex[:12]

        # 显式传入的 user_id 优先
        if user_id is not None:
            task.user_id = user_id

        logger.info(
            "task_entry.submit trace_id=%s entry_kind=%s module=%s "
            "message_len=%s user_id=%s",
            task.trace_id, task.entry_kind, task.module,
            len(task.message or ""), task.user_id,
        )

        # ---------- 2. 上下文绑定 ----------
        # 绑定请求级用户身份（request_context ContextVar），供深层服务按用户隔离
        ctx_token = None
        if task.user_id is not None:
            ctx_token = bind_user_id(task.user_id)

        try:
            # 注入归属与作用域口径到 context（供 Agent 内部模块处理器使用）
            ctx = dict(task.context or {})
            ctx["trace_id"] = task.trace_id
            if scope_user_id is not None:
                ctx["_scope_user_id"] = scope_user_id
            if active_scope_id is not None:
                ctx["_active_scope_id"] = active_scope_id
            if owner_user_id is not None:
                ctx["_owner_user_id"] = owner_user_id
            if extra_context:
                ctx.update(extra_context)
            task.context = ctx

            # ---------- 3. 委托 Agent 核心 ----------
            from backend.core.engine import HookLoopEngine

            if engine is not None:
                _engine = engine
            else:
                _engine = HookLoopEngine(
                    model_id=task.model_id,
                    user_id=task.user_id,
                    interactive=interactive,
                )

            # 构造 ChatRequest 兼容对象（HookLoopEngine.process 接收 ChatRequest）
            from backend.main import ChatRequest

            chat_req = ChatRequest(
                message=task.message,
                module=task.module,
                context=task.context,
                conversation_id=task.conversation_id,
                model_id=task.model_id,
                attachments=task.attachments,
            )

            result = await _engine.process(chat_req)

            # 确保 data 存在并写入 trace_id
            if not isinstance(result.get("data"), dict):
                result["data"] = {}
            result["data"]["trace_id"] = task.trace_id
            result["trace_id"] = task.trace_id
            return result
        finally:
            if ctx_token is not None:
                reset_user_id(ctx_token)


# ======================================================================
# 结果返回层
# ======================================================================


class ResultReturnLayer:
    """结果返回层。

    对应图1「结果返回层」：状态回传 → 输出封装 → 返回原表面。
    把 Agent 核心的原始输出封装为各入口可直接返回的标准化结构。
    """

    @staticmethod
    def package(
        result: Dict[str, Any],
        entry_kind: str = "http",
        trace_id: str = "",
    ) -> Dict[str, Any]:
        """封装 Agent 结果为标准化响应。

        :param result: Agent 原始输出 {reply, module, suggestions, data}
        :param entry_kind: 入口类型
        :param trace_id: 追踪 id
        :return: {status, reply, module, suggestions, data, trace_id}
        """
        data = result.get("data") or {}
        if not isinstance(data, dict):
            data = {}
        if trace_id and "trace_id" not in data:
            data["trace_id"] = trace_id
        return {
            "status": "ok",
            "reply": result.get("reply", ""),
            "module": result.get("module", "general"),
            "suggestions": result.get("suggestions") or [],
            "data": data,
            "trace_id": trace_id or data.get("trace_id", ""),
        }

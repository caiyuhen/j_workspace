"""Agent 生命周期钩子：可插拔注册 + 内置实现（审计 / PII 脱敏 / 合规 / 埋点 / 错误回退）。

钩子点：before_llm / after_llm / before_tool / after_tool / on_error。
单个钩子异常默认不阻断主流程；`blocking=True` 的钩子异常会抛出 HookBlockedError 阻断。
"""
from __future__ import annotations

import inspect
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

POINTS = ("before_llm", "after_llm", "before_tool", "after_tool", "on_error")

DISCLAIMER = "\n\n【免责声明】以上内容由 AI 生成，仅供健康管理参考，不能替代专业医疗诊断与治疗，请遵医嘱。"
MASK_TOKEN = "****"

_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_ID_RE = re.compile(r"(?<!\d)(\d{4})\d{10}(\d{3}[\dXx])(?!\d)")


class HookBlockedError(RuntimeError):
    """阻断型钩子异常：终止主流程。"""

    def __init__(self, point: str, hook_name: str, cause: Exception):
        super().__init__(f"钩子阻断 point={point} hook={hook_name}: {cause}")
        self.point = point
        self.hook_name = hook_name
        self.cause = cause


HookFn = Callable[[Any, dict], Any | Awaitable[Any]]


@dataclass
class HookEntry:
    point: str
    fn: HookFn
    priority: int = 0
    blocking: bool = False
    name: str = ""

    def __post_init__(self):
        if not self.name:
            self.name = getattr(self.fn, "__name__", "hook")


@dataclass
class HookRegistry:
    _hooks: dict[str, list[HookEntry]] = field(default_factory=lambda: defaultdict(list))

    def register(
        self, point: str, fn: HookFn, priority: int = 0, blocking: bool = False
    ) -> HookEntry:
        if point not in POINTS:
            raise ValueError(f"未知钩子点: {point}")
        entry = HookEntry(point=point, fn=fn, priority=priority, blocking=blocking)
        self._hooks[point].append(entry)
        self._hooks[point].sort(key=lambda e: e.priority)
        return entry

    def entries(self, point: str) -> list[HookEntry]:
        return list(self._hooks.get(point, []))

    async def run(self, point: str, payload: Any, ctx: dict | None = None) -> Any:
        """按优先级执行钩子；返回可能被改写后的 payload。"""
        ctx = ctx if ctx is not None else {}
        for entry in self.entries(point):
            try:
                result = entry.fn(payload, ctx)
                if inspect.isawaitable(result):
                    result = await result
                if result is not None:
                    payload = result
            except Exception as exc:  # noqa: BLE001  钩子异常隔离
                ctx.setdefault("hook_errors", []).append(
                    {"point": point, "hook": entry.name, "error": str(exc)}
                )
                if entry.blocking:
                    raise HookBlockedError(point, entry.name, exc) from exc
        return payload


# ---------------- 内置钩子 ----------------

def _mask_text(text: str) -> str:
    text = _PHONE_RE.sub(lambda m: f"{m.group(1)}{MASK_TOKEN}{m.group(2)}", text)
    text = _ID_RE.sub(lambda m: f"{m.group(1)}{MASK_TOKEN}{m.group(2)}", text)
    return text


def _mask_value(value: Any) -> Any:
    if isinstance(value, str):
        return _mask_text(value)
    if isinstance(value, dict):
        return {k: _mask_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_value(v) for v in value]
    return value


def pii_mask_hook(payload: Any, ctx: dict) -> Any:
    """对 payload 中的手机号 / 身份证号脱敏。"""
    return _mask_value(payload)


def compliance_hook(payload: Any, ctx: dict) -> Any:
    """为 LLM 输出追加医疗免责声明（幂等）。"""
    if not isinstance(payload, dict):
        return payload
    for key in ("content", "response", "reply", "answer", "text"):
        value = payload.get(key)
        if isinstance(value, str) and DISCLAIMER.strip() not in value:
            payload = {**payload, key: f"{value}{DISCLAIMER}"}
            break
    return payload


def metrics_hook(payload: Any, ctx: dict) -> Any:
    """记录钩子埋点（耗时/事件）到 ctx["metrics"]。"""
    ctx.setdefault("metrics", []).append(
        {"at": datetime.now(timezone.utc).isoformat(), "payload_keys": _keys(payload)}
    )
    return None  # 不改写 payload


def error_fallback_hook(payload: Any, ctx: dict) -> Any:
    """on_error：标记降级并提供友好提示。"""
    if isinstance(payload, dict):
        payload = {
            **payload,
            "fallback": True,
            "message": payload.get("message") or "服务暂时不可用，已切换离线模式。",
        }
    return payload


def _keys(payload: Any) -> list[str]:
    if isinstance(payload, dict):
        return list(payload.keys())
    return [type(payload).__name__]


def make_audit_hook(db) -> HookFn:
    """构造写 audit_log 的钩子（依赖 ctx 提供 action/hook 名）。"""

    def audit_log_hook(payload: Any, ctx: dict) -> None:
        from app.models.audit import AuditLog

        record = AuditLog(
            trace_id=ctx.get("trace_id"),
            patient_id=ctx.get("patient_id"),
            hook=ctx.get("hook_name") or "hook",
            action=ctx.get("action") or "run",
            payload=_safe_payload(payload),
        )
        db.add(record)
        db.commit()
        return None

    audit_log_hook.__name__ = "audit_log_hook"
    return audit_log_hook


def _safe_payload(payload: Any) -> dict | None:
    masked = _mask_value(payload)
    if isinstance(masked, dict):
        return masked
    return {"value": masked}


def build_default_registry(db=None) -> HookRegistry:
    """装配默认钩子：before_llm 脱敏、after_llm 合规、on_error 回退、埋点。"""
    registry = HookRegistry()
    registry.register("before_llm", pii_mask_hook, priority=10)
    registry.register("after_llm", compliance_hook, priority=10)
    registry.register("on_error", error_fallback_hook, priority=10)
    registry.register("before_tool", metrics_hook, priority=90)
    registry.register("after_tool", metrics_hook, priority=90)
    if db is not None:
        registry.register("after_llm", make_audit_hook(db), priority=50)
        registry.register("after_tool", make_audit_hook(db), priority=50)
    return registry

"""Loop（ReAct 多步循环）：decide → 执行工具 → observe，输出 SSE 事件流。

事件：token / tool_call / tool_result / done / error。
保护：max_steps、总超时、重复调用检测、Mock 回退。
"""
from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Protocol

from app.agent.harness import Harness, HarnessContext
from app.agent.hooks import HookRegistry
from app.agent.tools import ToolRegistry
from app.config import get_settings

# 决策连续失败达到该次数即断点收尾（保留已有观测，不做整轮丢弃）
MAX_DECIDE_RETRIES = 2


@dataclass
class Decision:
    """一步决策：调工具或直接回答。"""

    tool: str | None = None
    args: dict = field(default_factory=dict)
    answer: str | None = None
    thought: str = ""

    @property
    def is_tool(self) -> bool:
        return bool(self.tool)


class Decider(Protocol):
    def decide(
        self, messages: list[dict], tool_schemas: list[dict], observations: list[dict]
    ) -> Decision | Any: ...


@dataclass
class AgentLoop:
    db: Any
    harness: Harness
    tools: ToolRegistry
    hooks: HookRegistry | None = None
    decider: Any = None
    provider: Any = None
    llm: Any = None
    max_steps: int | None = None
    timeout: int | None = None

    def _limits(self) -> tuple[int, int]:
        settings = get_settings()
        return (
            self.max_steps or settings.max_agent_steps,
            self.timeout or settings.agent_timeout,
        )

    def _tool_ctx(self, ctx: HarnessContext) -> dict:
        return {
            "db": self.db,
            "provider": self.provider,
            "llm": self.llm,
            "patient_id": ctx.patient_id,
            "ooh_patient_id": ctx.ooh_patient_id,
        }

    async def run(
        self,
        patient_id: int,
        *,
        conversation_id: int | None = None,
        user_message: str | None = None,
    ) -> AsyncIterator[dict]:
        max_steps, timeout = self._limits()
        deadline = time.monotonic() + timeout
        trace_id = f"trace-{int(time.time() * 1000)}"

        try:
            ctx = self.harness.build(
                patient_id, conversation_id=conversation_id, user_message=user_message
            )
        except Exception as exc:  # noqa: BLE001
            yield {"event": "error", "data": {"message": str(exc)}}
            return

        tool_ctx = self._tool_ctx(ctx)
        hook_ctx = {
            "db": self.db,
            "trace_id": trace_id,
            "patient_id": patient_id,
            "action": "chat",
        }
        observations: list[dict] = []
        seen: set[str] = set()
        decide_errors = 0

        for step in range(max_steps):
            if time.monotonic() > deadline:
                yield {"event": "error", "data": {"message": "超时", "fallback": True}}
                fallback = _fallback_answer(observations)
                yield {"event": "token", "data": {"content": fallback}}
                yield {"event": "done", "data": {"content": fallback, "steps": step,
                                                 "flags": ctx.flags, "degraded": True}}
                return

            try:
                decision = await self._decide(ctx.messages, observations)
                decide_errors = 0
            except Exception as exc:  # noqa: BLE001  决策失败：保留断点，重试本步
                decide_errors += 1
                yield {
                    "event": "error",
                    "data": {"message": str(exc), "retryable": True, "attempt": decide_errors},
                }
                if decide_errors >= MAX_DECIDE_RETRIES:
                    # 断点收尾：不丢弃已完成步骤，用已有工具结果给出兜底回答
                    fallback = _fallback_answer(observations)
                    yield {"event": "token", "data": {"content": fallback}}
                    yield {"event": "done", "data": {"content": fallback, "steps": step + 1,
                                                     "flags": ctx.flags, "degraded": True}}
                    return
                continue

            if not decision.is_tool:
                answer = decision.answer or ""
                yield {"event": "token", "data": {"content": answer}}
                yield {"event": "done", "data": {"content": answer, "steps": step + 1,
                                                 "flags": ctx.flags}}
                return

            signature = f"{decision.tool}:{sorted(decision.args.items())}"
            if signature in seen:
                yield {"event": "error", "data": {"message": "检测到重复工具调用，已终止"}}
                break
            seen.add(signature)

            yield {"event": "tool_call", "data": {"tool": decision.tool, "args": decision.args}}

            try:
                result = await self._execute_tool(
                    decision.tool, decision.args, tool_ctx, hook_ctx
                )
            except Exception as exc:  # noqa: BLE001
                result = {"error": str(exc)}
                if self.hooks is not None:
                    await self.hooks.run(
                        "on_error",
                        {"tool": decision.tool, "message": str(exc)},
                        hook_ctx,
                    )
                yield {"event": "error", "data": {"message": str(exc), "tool": decision.tool}}

            observations.append({"tool": decision.tool, "result": result})
            ctx.messages.append(
                {"role": "tool", "name": decision.tool, "content": _to_text(result)}
            )
            yield {"event": "tool_result", "data": {"tool": decision.tool, "result": result}}

        # 触达步数上限 / 超时 / 重复：以 done 收尾（截断）
        yield {"event": "done", "data": {"content": "", "truncated": True,
                                         "steps": max_steps, "flags": ctx.flags}}

    # ---------- 内部 ----------
    async def _decide(self, messages: list[dict], observations: list[dict]) -> Decision:
        if self.decider is None:
            return Decision(answer="")
        result = self.decider.decide(messages, self.tools.to_openai_schema(), observations)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, Decision):
            return result
        if isinstance(result, dict):
            return Decision(
                tool=result.get("tool"),
                args=result.get("args") or {},
                answer=result.get("answer"),
                thought=result.get("thought") or "",
            )
        return Decision(answer=str(result))

    async def _execute_tool(
        self, name: str, args: dict, tool_ctx: dict, hook_ctx: dict
    ) -> Any:
        payload: dict = {"tool": name, "args": args}
        if self.hooks is not None:
            payload = await self.hooks.run("before_tool", payload, {**hook_ctx, "tool": name})
        raw = await self.tools.execute(payload.get("tool") or name, payload.get("args") or {}, tool_ctx)
        if self.hooks is not None:
            wrapped = await self.hooks.run(
                "after_tool",
                {"tool": name, "args": args, "result": raw},
                {**hook_ctx, "tool": name},
            )
            if isinstance(wrapped, dict) and "result" in wrapped:
                return wrapped["result"]
        return raw

    async def collect(
        self,
        patient_id: int,
        *,
        conversation_id: int | None = None,
        user_message: str | None = None,
    ) -> list[dict]:
        return [
            event
            async for event in self.run(
                patient_id, conversation_id=conversation_id, user_message=user_message
            )
        ]


def _to_text(value: Any) -> str:
    import json

    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _fallback_answer(observations: list[dict]) -> str:
    """断点收尾回答：大模型不可用时，用已采集的工具结果给出可用信息。"""
    if not observations:
        return "抱歉，智能助手暂时无法连接大模型服务，请稍后重试。"
    tools = "、".join(o.get("tool", "") for o in observations)
    return (
        "大模型服务当前不可用，已为您返回断点前查询到的数据（"
        f"{tools}），详细解读请稍后重试。"
    )


class LlmDecider:
    """基于 LlmClient 的决策器：要求模型输出 {"action":"tool"|"answer", ...} JSON。"""

    def __init__(self, llm, max_steps_hint: int = 6):
        self.llm = llm

    def decide(
        self, messages: list[dict], tool_schemas: list[dict], observations: list[dict]
    ) -> Decision:
        shortcut = _shortcut_decision(messages, tool_schemas, observations)
        if shortcut is not None:
            return shortcut
        tool_names = [t["function"]["name"] for t in tool_schemas]
        prompt = (
            "你是健康管理 Agent 的决策器。根据对话与工具结果决定下一步：\n"
            '只输出 JSON：{"action":"tool","tool":"<name>","args":{...}} 或 '
            '{"action":"answer","answer":"<回答>"}。\n'
            f"可用工具：{tool_names}\n"
            f"对话：{_to_text(messages[-6:])}\n"
            f"已有工具结果：{_to_text(observations)}\n"
            "若信息已足够回答，请直接给 answer。"
        )
        result = self.llm.chat(prompt, use_rag=True)
        if (result.get("rag_meta") or {}).get("fallback_reason"):
            # 大模型不可用已回退 Mock：此时 response 是 prompt 回显，绝不能当回答用
            return Decision(answer=_fallback_answer(observations))
        text = result.get("response") or result.get("reply") or ""
        parsed = _extract_json(text)
        if not parsed:
            return Decision(answer=text)
        if parsed.get("action") == "tool":
            return Decision(tool=parsed.get("tool"), args=parsed.get("args") or {})
        return Decision(answer=parsed.get("answer") or text)


def _extract_json(text: str) -> dict | None:
    from app.adapters.llm.client import extract_json

    return extract_json(text)


def _shortcut_decision(
    messages: list[dict],
    tool_schemas: list[dict],
    observations: list[dict],
) -> Decision | None:
    user_text = " ".join(
        str(m.get("content") or "") for m in messages if m.get("role") == "user"
    ).strip()
    if not user_text:
        return None
    if not _is_plan_query(user_text):
        return None

    tool_names = [t["function"]["name"] for t in tool_schemas]
    last = observations[-1] if observations else None
    if last is None and "get_health_plan" in tool_names:
        return Decision(tool="get_health_plan")

    if last and last.get("tool") == "get_health_plan":
        result = last.get("result") or {}
        if result.get("needGenerate"):
            return Decision(answer="您当前还没有健康管理计划，请前往计划页点击「一键生成计划」发起。")
        plan = result.get("plan")
        if plan:
            return Decision(answer=_plan_answer(plan))

    if last and last.get("tool") == "generate_health_plan":
        result = last.get("result") or {}
        plan = result.get("plan")
        if plan:
            return Decision(answer=_plan_answer(plan))
    return None


def _is_plan_query(text: str) -> bool:
    normalized = text.replace(" ", "")
    return "健康管理计划" in normalized or ("计划" in normalized and "什么" in normalized)


def _plan_answer(plan: dict) -> str:
    title = plan.get("title") or "健康管理计划"
    confirmation = plan.get("confirmation")
    status = plan.get("status")
    confirm_text = {
        "PENDING": "待医护确认",
        "CONFIRMED": "已确认",
        "REJECTED": "已驳回",
    }.get(confirmation, confirmation or "未知状态")
    status_text = {
        "DRAFT": "草稿",
        "CONFIRMED": "已确认",
        "ACTIVE": "执行中",
        "ARCHIVED": "已归档",
    }.get(status, status or "未知状态")
    recent = plan.get("recentTrend")
    parts = [f"您当前的健康管理计划是《{title}》。", f"当前状态：{status_text}，{confirm_text}。"]
    if recent:
        parts.append(f"近期趋势：{recent}")
    if confirmation == "PENDING":
        parts.append("计划需医护确认后，才能继续生成任务和参与评估。")
    return "".join(parts)


def build_loop(
    db,
    provider,
    llm,
    decider=None,
    *,
    tools=None,
    hooks=None,
    max_steps: int | None = None,
    timeout: int | None = None,
) -> AgentLoop:
    """便捷装配：Harness + Tools + Hooks + Loop。"""
    from app.agent.builtin_tools import build_tools
    from app.agent.hooks import build_default_registry

    registry = build_tools() if tools is None else tools
    hook_registry = build_default_registry(db) if hooks is None else hooks
    return AgentLoop(
        db=db,
        harness=Harness(db, provider, llm),
        tools=registry,
        hooks=hook_registry,
        decider=decider or LlmDecider(llm),
        provider=provider,
        llm=llm,
        max_steps=max_steps,
        timeout=timeout,
    )

"""AgentLoop：决策→工具→观察循环、事件序列、步数/重复保护。"""
from __future__ import annotations

import pytest

from app.adapters.llm.mock import doc_qa_answer, plan_content, tasks_content
from app.adapters.ooh.provider import MockOohProvider
from app.agent.loop import MAX_DECIDE_RETRIES, AgentLoop, Decision, build_loop
from app.models.patient import Patient


class _StubLlm:
    def generate_plan(self, patient_context: dict) -> dict:
        return plan_content(patient_context)

    def generate_tasks(self, plan: dict, patient_context: dict | None = None) -> dict:
        return tasks_content(plan)

    def doc_qa_ask(self, query: str, top_k: int = 3) -> dict:
        return doc_qa_answer(query)

    def chat(self, prompt: str, **opts) -> dict:
        return {"response": "ok"}


class ScriptedDecider:
    def __init__(self, decisions: list[Decision]):
        self.decisions = decisions
        self.i = 0
        self.seen_messages: list[list[dict]] = []

    def decide(self, messages, schemas, observations) -> Decision:
        self.seen_messages.append(list(messages))
        idx = min(self.i, len(self.decisions) - 1)
        self.i += 1
        return self.decisions[idx]


class AlwaysToolDecider:
    def __init__(self):
        self.i = 0

    def decide(self, messages, schemas, observations) -> Decision:
        self.i += 1
        return Decision(tool="get_patient_profile", args={"n": self.i})


class FailingToolDecider:
    def decide(self, messages, schemas, observations) -> Decision:
        return Decision(tool="not_exists", args={})


class FlakyDecider:
    """首次决策抛错，之后正常回答：验证断点重试后继续执行。"""

    def __init__(self):
        self.calls = 0

    def decide(self, messages, schemas, observations) -> Decision:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("llm down")
        return Decision(answer="已恢复")


class BrokenDecider:
    """每次决策均抛错：验证重试达上限后断点收尾（不丢整轮）。"""

    def decide(self, messages, schemas, observations) -> Decision:
        raise RuntimeError("llm down")


@pytest.fixture
def patient(db) -> Patient:
    p = Patient(ooh_patient_id=7001, phone="13300007001", name="吴十")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _loop(db, decider, **kw) -> AgentLoop:
    return build_loop(db, MockOohProvider(), _StubLlm(), decider, **kw)


def _events(events: list[dict]) -> list[str]:
    return [e["event"] for e in events]


@pytest.mark.asyncio
async def test_tool_then_answer_event_sequence(db, patient):
    decider = ScriptedDecider(
        [Decision(tool="get_health_plan"), Decision(answer="您目前没有有效计划")]
    )
    loop = _loop(db, decider)

    events = await loop.collect(patient.id, user_message="我的计划呢")

    assert _events(events) == ["tool_call", "tool_result", "token", "done"]
    assert events[0]["data"]["tool"] == "get_health_plan"
    assert events[2]["data"]["content"] == "您目前没有有效计划"
    assert events[3]["data"]["steps"] == 2


@pytest.mark.asyncio
async def test_direct_answer_no_tool(db, patient):
    decider = ScriptedDecider([Decision(answer="你好")])
    loop = _loop(db, decider)

    events = await loop.collect(patient.id)

    assert _events(events) == ["token", "done"]


@pytest.mark.asyncio
async def test_max_steps_truncates_to_done(db, patient):
    loop = _loop(db, AlwaysToolDecider(), max_steps=2)

    events = await loop.collect(patient.id)

    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["truncated"] is True
    assert _events(events).count("tool_call") == 2


@pytest.mark.asyncio
async def test_repeat_tool_detection(db, patient):
    decider = ScriptedDecider(
        [Decision(tool="get_patient_profile"), Decision(tool="get_patient_profile")]
    )
    loop = _loop(db, decider, max_steps=5)

    events = await loop.collect(patient.id)

    assert any(e["event"] == "error" for e in events)
    assert _events(events).count("tool_call") == 1
    assert events[-1]["event"] == "done"


@pytest.mark.asyncio
async def test_tool_error_emits_error_event(db, patient):
    loop = _loop(db, FailingToolDecider(), max_steps=1)

    events = await loop.collect(patient.id)

    assert events[0]["event"] == "tool_call"
    assert any(e["event"] == "error" for e in events)


@pytest.mark.asyncio
async def test_missing_patient_emits_error(db):
    loop = _loop(db, ScriptedDecider([Decision(answer="hi")]))

    events = await loop.collect(999999)

    assert events == [{"event": "error", "data": {"message": "患者不存在: 999999"}}]


@pytest.mark.asyncio
async def test_observations_feed_back_to_decider(db, patient):
    decider = ScriptedDecider(
        [Decision(tool="get_patient_profile"), Decision(answer="done")]
    )
    loop = _loop(db, decider)

    await loop.collect(patient.id)

    # 第二轮 decide 时，messages 中应包含上一步的工具观察（role=tool）
    assert any(m.get("role") == "tool" for m in decider.seen_messages[-1])


@pytest.mark.asyncio
async def test_decide_error_retries_then_recovers(db, patient):
    """决策失败不中断：保留断点重试，恢复后继续给出回答。"""
    decider = FlakyDecider()
    loop = _loop(db, decider, max_steps=3)

    events = await loop.collect(patient.id)

    assert _events(events) == ["error", "token", "done"]
    assert events[1]["data"]["content"] == "已恢复"
    assert decider.calls == 2


@pytest.mark.asyncio
async def test_decide_error_degrades_after_threshold(db, patient):
    """连续失败达上限：断点收尾，仍输出 token + done（degraded），不整轮丢弃。"""
    loop = _loop(db, BrokenDecider(), max_steps=5)

    events = await loop.collect(patient.id)

    assert _events(events).count("error") == MAX_DECIDE_RETRIES
    assert any(e["event"] == "token" for e in events)
    assert events[-1]["event"] == "done"
    assert events[-1]["data"]["degraded"] is True


class _FallbackLlm:
    """chat 因大模型不可用回退 Mock：response 是 prompt 回显。"""

    def chat(self, prompt: str, **opts) -> dict:
        return {
            "response": f"（离线示例回答）已收到您的问题：{prompt[:60]}",
            "rag_meta": {"rag_used": False, "fallback_reason": "llm_unreachable"},
        }


def test_llm_decider_ignores_mock_fallback_echo():
    """回退 Mock 时，绝不能把 prompt 回显当作回答。"""
    from app.agent.loop import LlmDecider

    decision = LlmDecider(_FallbackLlm()).decide(
        [{"role": "user", "content": "帮我看看计划"}],
        [{"function": {"name": "get_health_plan"}}],
        [],
    )

    assert decision.tool is None
    assert "无法连接大模型服务" in decision.answer


def test_llm_decider_mock_fallback_surfaces_observations():
    """有断点前工具结果时，回退回答应带出已采集的数据。"""
    from app.agent.loop import LlmDecider

    decision = LlmDecider(_FallbackLlm()).decide(
        [{"role": "user", "content": "x"}],
        [{"function": {"name": "get_health_plan"}}],
        [{"tool": "get_health_plan", "result": {}}],
    )

    assert "get_health_plan" in decision.answer


class _SpyLlm:
    def __init__(self):
        self.calls = 0

    def chat(self, prompt: str, **opts) -> dict:
        self.calls += 1
        return {"response": '{"action":"answer","answer":"ok"}'}


def test_llm_decider_shortcuts_plan_query_without_calling_llm():
    """明确的计划查询应直接走 get_health_plan，不等待大模型决策。"""
    from app.agent.loop import LlmDecider

    llm = _SpyLlm()
    decision = LlmDecider(llm).decide(
        [{"role": "user", "content": "我的健康管理计划是什么？"}],
        [{"function": {"name": "get_health_plan"}}],
        [],
    )

    assert decision.tool == "get_health_plan"
    assert llm.calls == 0


def test_llm_decider_shortcuts_plan_missing_returns_guidance():
    """计划查询发现 needGenerate=true 时，直接提示去计划页显式发起。"""
    from app.agent.loop import LlmDecider

    llm = _SpyLlm()
    decision = LlmDecider(llm).decide(
        [{"role": "user", "content": "我的健康管理计划是什么？"}],
        [
            {"function": {"name": "get_health_plan"}},
            {"function": {"name": "generate_health_plan"}},
        ],
        [{"tool": "get_health_plan", "result": {"needGenerate": True, "plan": None}}],
    )

    assert decision.tool is None
    assert "计划页" in decision.answer
    assert "一键生成计划" in decision.answer
    assert llm.calls == 0


def test_llm_decider_shortcuts_plan_answer_from_tool_result():
    """已有计划工具结果时，直接给出可读回答，不再依赖大模型润色。"""
    from app.agent.loop import LlmDecider

    llm = _SpyLlm()
    decision = LlmDecider(llm).decide(
        [{"role": "user", "content": "我的健康管理计划是什么？"}],
        [{"function": {"name": "get_health_plan"}}],
        [
            {
                "tool": "get_health_plan",
                "result": {
                    "needGenerate": False,
                    "plan": {
                        "title": "健康管理计划核心模板",
                        "confirmation": "PENDING",
                        "status": "DRAFT",
                    },
                },
            }
        ],
    )

    assert decision.tool is None
    assert "健康管理计划核心模板" in decision.answer
    assert "待医护确认" in decision.answer
    assert llm.calls == 0

"""端到端（全程 Mock 离线）：无计划 → 对话触发计划/任务生成 → 完成 → 评估 → 图表；含定时任务。"""
from __future__ import annotations

import pytest

from app.adapters.llm.mock import doc_qa_answer, plan_content, tasks_content
from app.adapters.ooh.provider import MockOohProvider
from app.agent.loop import Decision, build_loop
from app.models.patient import Patient
from app.services.assess_service import AssessService
from app.services.chart_service import ChartService
from app.services.plan_service import PlanService
from app.services.task_service import TaskService


class _StubLlm:
    def generate_plan(
        self, patient_context: dict, feedback: list[str] | None = None, on_retry=None
    ) -> dict:
        return plan_content(patient_context)

    def generate_tasks(self, plan: dict, patient_context: dict | None = None) -> dict:
        return tasks_content(plan)

    def chat(self, prompt: str, **opts) -> dict:
        return {"response": "ok"}

    def doc_qa_ask(self, query: str, top_k: int = 3) -> dict:
        return doc_qa_answer(query)


class ScriptedDecider:
    def __init__(self, decisions: list[Decision]):
        self.decisions = decisions
        self.i = 0

    def decide(self, messages, schemas, observations) -> Decision:
        idx = min(self.i, len(self.decisions) - 1)
        self.i += 1
        return self.decisions[idx]


@pytest.fixture
def patient(db) -> Patient:
    p = Patient(
        ooh_patient_id=8001,
        phone="13200008001",
        name="郑十一",
        diseases=["diabetes", "hypertension"],
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


@pytest.mark.asyncio
async def test_e2e_offline_pipeline(db, patient):
    llm = _StubLlm()
    plan_service = PlanService(db, llm, MockOohProvider())
    task_service = TaskService(db, llm)

    # 1) Agent 生成计划（脚本化决策：查计划 → 生成计划 → 收尾）
    decider = ScriptedDecider(
        [
            Decision(tool="get_health_plan"),
            Decision(tool="generate_health_plan"),
            Decision(answer="已为您生成健康管理计划，待医护确认后即可查看任务。"),
        ]
    )
    loop = build_loop(db, MockOohProvider(), llm, decider)

    events = await loop.collect(patient.id, user_message="帮我生成健康管理计划")
    kinds = [e["event"] for e in events]
    assert kinds[-1] == "done"
    assert kinds.count("tool_call") == 2

    # 2) 计划已生成，但处于草稿待确认态
    plan = plan_service.get_valid_plan(patient.id)
    assert plan is not None
    assert plan.status == "DRAFT"
    assert plan.confirmation == "PENDING"
    # 严格阻塞：未确认计划不可用于生成任务/评估
    assert plan_service.get_active_plan(patient.id) is None

    # 3) 人工确认（由外部医护系统回调）
    plan_service.confirm(plan.id, "CONFIRMED", reviewer="医护A", comment="同意")
    active = plan_service.get_active_plan(patient.id)
    assert active is not None and active.id == plan.id
    assert active.status == "ACTIVE"

    # 4) 确认后生成任务并完成
    tasks = task_service.generate(patient.id, active)
    assert len(tasks) == 6
    for t in tasks:
        task_service.complete(t.id, value=6.0)

    # 5) 维度评估（疾病档案驱动：diabetes + hypertension → 7 维）
    assessment = AssessService(db).evaluate(patient.id, active.id, period="weekly")
    assert len(assessment.dimensions) == 7
    assert assessment.total_score is not None

    # 6) 图表
    dashboard = ChartService(db).dashboard(patient.id, active.id)
    assert set(dashboard["charts"].keys()) == {"radar", "completion", "trend"}
    assert len(dashboard["charts"]["radar"]["radar"]["indicator"]) == 7


def test_scheduler_daily_maintenance_regenerates_tasks(db, patient):
    from app.scheduler import daily_task_maintenance

    llm = _StubLlm()
    plan_service = PlanService(db, llm, MockOohProvider())
    plan = plan_service.get_or_generate(patient.id)
    plan_service.confirm(plan.id, "CONFIRMED")

    task_service = TaskService(db, llm)
    tasks = task_service.generate(patient.id, plan)
    for t in tasks:
        task_service.complete(t.id)

    created = daily_task_maintenance()

    assert created == 6
    fresh = task_service.get_active(patient.id, plan.id)
    assert len(fresh) == 6
    assert all(t.status == "PENDING" for t in fresh)


def test_scheduler_weekly_assessment(db, patient):
    from app.scheduler import weekly_assessment

    llm = _StubLlm()
    plan_service = PlanService(db, llm, MockOohProvider())
    plan = plan_service.get_or_generate(patient.id)
    plan_service.confirm(plan.id, "CONFIRMED")

    count = weekly_assessment()

    assert count == 1
    history = AssessService(db).history(patient.id)
    assert len(history) == 1
    assert len(history[0].dimensions) == 7

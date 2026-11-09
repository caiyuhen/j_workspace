"""Agent Tools：schema 正确性 + 各工具打通对应领域服务。"""
from __future__ import annotations

import pytest

from app.adapters.llm.mock import doc_qa_answer, plan_content, tasks_content
from app.adapters.ooh.provider import MockOohProvider
from app.agent.builtin_tools import build_tools
from app.models.patient import Patient
from app.services.plan_service import PlanService

_TOOL_NAMES = {
    "get_patient_profile",
    "get_health_plan",
    "generate_health_plan",
    "get_tasks",
    "generate_tasks",
    "evaluate_tasks",
    "render_chart",
    "doc_qa",
}


class _StubLlm:
    def generate_plan(
        self, patient_context: dict, feedback: list[str] | None = None, on_retry=None
    ) -> dict:
        return plan_content(patient_context)

    def generate_tasks(self, plan: dict, patient_context: dict | None = None) -> dict:
        return tasks_content(plan)

    def doc_qa_ask(self, query: str, top_k: int = 3) -> dict:
        return doc_qa_answer(query)


def _ctx(db, patient: Patient) -> dict:
    return {
        "db": db,
        "provider": MockOohProvider(),
        "llm": _StubLlm(),
        "patient_id": patient.id,
        "ooh_patient_id": patient.ooh_patient_id,
    }


def _confirm_plan(db, patient: Patient) -> None:
    """生成计划并经人工确认，使其可用于任务/评估。"""
    service = PlanService(db, _StubLlm(), MockOohProvider())
    plan = service.get_or_generate(patient.id)
    service.confirm(plan.id, "CONFIRMED")


@pytest.fixture
def patient(db) -> Patient:
    p = Patient(
        ooh_patient_id=5001,
        phone="13500005001",
        name="孙八",
        diseases=["diabetes", "hypertension"],
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def test_registry_has_all_tools_with_schema():
    registry = build_tools()

    assert set(registry.names()) == _TOOL_NAMES
    schema = registry.to_openai_schema()
    assert len(schema) == 8
    for item in schema:
        assert item["type"] == "function"
        assert item["function"]["name"]
        assert item["function"]["description"]
        assert item["function"]["parameters"]["type"] == "object"


@pytest.mark.asyncio
async def test_get_patient_profile(db, patient):
    registry = build_tools()
    result = await registry.execute("get_patient_profile", {}, _ctx(db, patient))

    assert result["patientId"] == patient.ooh_patient_id
    assert set(result.keys()) == {
        "patientId",
        "deviceData",
        "surveyResults",
        "taskCompletion",
        "diagnosis",
    }


@pytest.mark.asyncio
async def test_get_health_plan_need_generate(db, patient):
    registry = build_tools()
    result = await registry.execute("get_health_plan", {}, _ctx(db, patient))
    assert result["needGenerate"] is True
    assert result["plan"] is None


@pytest.mark.asyncio
async def test_generate_health_plan_then_get(db, patient):
    registry = build_tools()
    ctx = _ctx(db, patient)

    generated = await registry.execute("generate_health_plan", {}, ctx)
    assert generated["plan"]["id"] is not None

    fetched = await registry.execute("get_health_plan", {}, ctx)
    assert fetched["needGenerate"] is False
    assert fetched["plan"]["id"] == generated["plan"]["id"]


@pytest.mark.asyncio
async def test_generate_tasks_and_get_tasks(db, patient):
    registry = build_tools()
    ctx = _ctx(db, patient)
    _confirm_plan(db, patient)

    generated = await registry.execute("generate_tasks", {}, ctx)
    assert len(generated["tasks"]) == 6

    fetched = await registry.execute("get_tasks", {}, ctx)
    assert fetched["needGenerate"] is False
    assert len(fetched["tasks"]) == 6


@pytest.mark.asyncio
async def test_tasks_blocked_until_plan_confirmed(db, patient):
    """计划未确认时，任务/评估类工具统一返回 blocked。"""
    registry = build_tools()
    ctx = _ctx(db, patient)

    # 先生成（未确认）计划
    await registry.execute("generate_health_plan", {}, ctx)

    for tool in ("get_tasks", "generate_tasks"):
        result = await registry.execute(tool, {}, ctx)
        assert result["blocked"] is True
        assert result["reason"] == "PLAN_PENDING_CONFIRMATION"

    evaluated = await registry.execute("evaluate_tasks", {}, ctx)
    assert evaluated["blocked"] is True
    assert evaluated["reason"] == "PLAN_PENDING_CONFIRMATION"


@pytest.mark.asyncio
async def test_evaluate_tasks_returns_dimensions(db, patient):
    registry = build_tools()
    ctx = _ctx(db, patient)
    _confirm_plan(db, patient)
    await registry.execute("generate_tasks", {}, ctx)

    result = await registry.execute("evaluate_tasks", {}, ctx)

    assert len(result["dimensions"]) == 7
    assert result["totalScore"] is not None
    assert result["level"] in {"优", "良", "中", "差"}


@pytest.mark.asyncio
async def test_render_chart_returns_option(db, patient):
    registry = build_tools()
    _confirm_plan(db, patient)
    result = await registry.execute("render_chart", {}, _ctx(db, patient))

    assert set(result["charts"].keys()) == {"radar", "completion", "trend"}


@pytest.mark.asyncio
async def test_doc_qa(db, patient):
    registry = build_tools()
    result = await registry.execute("doc_qa", {"query": "饮食建议"}, _ctx(db, patient))

    assert "answer" in result


@pytest.mark.asyncio
async def test_unknown_tool_raises(db, patient):
    registry = build_tools()
    with pytest.raises(KeyError):
        await registry.execute("not_exists", {}, _ctx(db, patient))

"""Harness：上下文装配、计划/任务缺失标记、会话记忆。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.adapters.llm.mock import plan_content, tasks_content
from app.adapters.ooh.provider import MockOohProvider
from app.agent.harness import Harness
from app.models.attachment import Attachment
from app.models.conversation import Conversation, Message
from app.models.patient import Patient
from app.models.plan import HealthPlan
from app.services.task_service import TaskService


class _StubLlm:
    def generate_tasks(self, plan: dict, patient_context: dict | None = None) -> dict:
        return tasks_content(plan)

    def chat(self, prompt: str, **opts) -> dict:
        return {"response": "ok"}


@pytest.fixture
def patient(db) -> Patient:
    p = Patient(ooh_patient_id=6001, phone="13400006001", name="周九")
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _make_plan(db, patient, *, expired: bool = False, status: str = "ACTIVE") -> HealthPlan:
    now = datetime.now(timezone.utc)
    plan = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        status=status,
        title="计划",
        plan_content=plan_content(),
        valid_from=now - timedelta(days=90),
        valid_to=now - timedelta(days=1) if expired else now + timedelta(days=90),
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def test_build_flags_need_plan_when_none(db, patient):
    ctx = Harness(db, MockOohProvider(), _StubLlm()).build(patient.id)

    assert ctx.flags["need_plan"] is True
    assert ctx.flags["need_tasks"] is True
    assert ctx.plan is None
    assert ctx.patient_id == patient.id
    assert ctx.ooh_patient_id == patient.ooh_patient_id


def test_build_flags_need_plan_when_expired(db, patient):
    _make_plan(db, patient, expired=True)
    ctx = Harness(db, MockOohProvider(), _StubLlm()).build(patient.id)

    assert ctx.flags["need_plan"] is True


def test_build_valid_plan_no_need(db, patient):
    _make_plan(db, patient)
    ctx = Harness(db, MockOohProvider(), _StubLlm()).build(patient.id)

    assert ctx.flags["need_plan"] is False
    assert ctx.plan is not None
    assert ctx.plan["title"] == "计划"
    # 有效计划但无任务 → 仍需生成任务
    assert ctx.flags["need_tasks"] is True


def test_build_with_pending_tasks_no_need(db, patient):
    plan = _make_plan(db, patient)
    llm = _StubLlm()
    TaskService(db, llm).generate(patient.id, plan)

    ctx = Harness(db, MockOohProvider(), llm).build(patient.id)

    assert ctx.flags["need_tasks"] is False
    assert len(ctx.tasks) == 6


def test_system_prompt_rendered_no_placeholder(db, patient):
    ctx = Harness(db, MockOohProvider(), _StubLlm()).build(patient.id)

    assert "{patient_profile}" not in ctx.system_prompt
    assert "{plan_summary}" not in ctx.system_prompt
    assert "全病程健康管理助手" in ctx.system_prompt


def test_history_and_attachments_included(db, patient):
    conversation = Conversation(patient_id=patient.id, title="会话")
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    db.add(Message(conversation_id=conversation.id, role="user", content="我血糖高吗"))
    db.add(Message(conversation_id=conversation.id, role="assistant", content="请规律监测"))
    db.add(
        Attachment(
            patient_id=patient.id,
            conversation_id=conversation.id,
            file_name="report.pdf",
            file_path="/files/report.pdf",
            content_type="application/pdf",
            rag_ready=True,
        )
    )
    db.commit()

    ctx = Harness(db, MockOohProvider(), _StubLlm()).build(
        patient.id, conversation_id=conversation.id, user_message="给我建议"
    )

    roles = [m["role"] for m in ctx.messages]
    assert roles[0] == "system"
    assert "user" in roles and "assistant" in roles
    assert ctx.messages[-1] == {"role": "user", "content": "给我建议"}
    assert len(ctx.attachments) == 1
    assert ctx.attachments[0]["fileName"] == "report.pdf"
    assert ctx.rag["use_rag"] is True
    assert ctx.rag["retrieval_methods"] == ["milvus"]
    assert "/files/report.pdf" in ctx.rag["file_paths"]

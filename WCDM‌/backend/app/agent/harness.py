"""Harness（上下文装配器）：把系统提示词、患者档案、计划、任务、会话记忆、附件、RAG 装配为 HarnessContext。"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.client import DEFAULT_RETRIEVAL
from app.adapters.ooh.provider import PatientDataProvider
from app.agent.llm_gateway import AgentLlm
from app.config import get_settings
from app.models.attachment import Attachment
from app.models.conversation import Message
from app.models.patient import Patient
from app.prompts.service import PromptService
from app.services.plan_service import PlanService
from app.services.task_service import TaskService


@dataclass
class HarnessContext:
    system_prompt: str = ""
    messages: list[dict] = field(default_factory=list)
    patient_profile: dict = field(default_factory=dict)
    plan: dict | None = None
    tasks: list[dict] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)
    rag: dict = field(default_factory=dict)
    flags: dict = field(default_factory=dict)
    patient_id: int | None = None
    ooh_patient_id: int | None = None


class Harness:
    def __init__(
        self,
        db: Session,
        provider: PatientDataProvider | None = None,
        llm: AgentLlm | None = None,
    ):
        self.db = db
        self.provider = provider
        self.llm = llm

    def build(
        self,
        patient_id: int,
        *,
        conversation_id: int | None = None,
        user_message: str | None = None,
    ) -> HarnessContext:
        settings = get_settings()
        patient = self.db.get(Patient, patient_id)
        if patient is None:
            raise ValueError(f"患者不存在: {patient_id}")

        profile = self._patient_profile(patient)
        plan_summary, need_plan = self._plan_section(patient_id)
        tasks, need_tasks = self._task_section(patient_id)
        attachments = self._attachments(patient_id, conversation_id)
        rag = self._rag_section(attachments)
        history = self._history(conversation_id, settings.history_window)

        system_prompt = PromptService(self.db, self.llm).render(
            "agent_system",
            {
                "patient_profile": _brief(profile),
                "plan_summary": _brief(plan_summary),
                "task_summary": _brief(tasks),
                "rag_context": _brief(rag),
            },
        )

        messages: list[dict] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        if user_message:
            messages.append({"role": "user", "content": user_message})

        return HarnessContext(
            system_prompt=system_prompt,
            messages=messages,
            patient_profile=profile,
            plan=plan_summary,
            tasks=tasks,
            attachments=attachments,
            rag=rag,
            flags={"need_plan": need_plan, "need_tasks": need_tasks},
            patient_id=patient.id,
            ooh_patient_id=patient.ooh_patient_id,
        )

    # ---------- 各区块 ----------
    def _patient_profile(self, patient: Patient) -> dict:
        profile: dict = {"patientId": patient.ooh_patient_id, "name": patient.name}
        if self.provider is None:
            return profile
        try:
            profile["deviceData"] = self.provider.get_device_data(patient.ooh_patient_id)
            profile["surveyResults"] = self.provider.get_survey_results(patient.ooh_patient_id)
            profile["diagnosis"] = self.provider.get_diagnosis(patient.ooh_patient_id)
        except Exception:  # 数据源不可达时降级，不阻断装配
            pass
        return profile

    def _plan_section(self, patient_id: int) -> tuple[dict | None, bool]:
        service = PlanService(self.db, self.llm, self.provider)
        plan = service.get_valid_plan(patient_id)
        if plan is None:
            return None, True
        return PlanService.to_summary(plan), False

    def _task_section(self, patient_id: int) -> tuple[list[dict], bool]:
        plan_service = PlanService(self.db, self.llm, self.provider)
        plan = plan_service.get_valid_plan(patient_id)
        service = TaskService(self.db, self.llm)
        if plan is None:
            return [], True
        tasks = service.list_by_plan(patient_id, plan.id)
        need = service.need_regenerate(patient_id, plan.id)
        return [TaskService.to_summary(t) for t in tasks], need

    def _attachments(self, patient_id: int, conversation_id: int | None) -> list[dict]:
        stmt = select(Attachment).where(Attachment.patient_id == patient_id)
        if conversation_id is not None:
            stmt = stmt.where(Attachment.conversation_id == conversation_id)
        rows = self.db.execute(stmt).scalars().all()
        return [
            {
                "id": a.id,
                "fileName": a.file_name,
                "filePath": a.file_path,
                "contentType": a.content_type,
                "ragReady": a.rag_ready,
            }
            for a in rows
        ]

    @staticmethod
    def _rag_section(attachments: list[dict]) -> dict:
        return {
            "use_rag": True,
            "retrieval_methods": list(DEFAULT_RETRIEVAL),
            "file_paths": [a["filePath"] for a in attachments if a.get("filePath")],
        }

    def _history(self, conversation_id: int | None, window: int) -> list[dict]:
        if conversation_id is None:
            return []
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(window)
        )
        rows = list(self.db.execute(stmt).scalars().all())
        rows.reverse()
        return [
            {"role": m.role, "content": m.content}
            for m in rows
            if m.role in ("user", "assistant") and m.content
        ]


def _brief(value: object, limit: int = 1200) -> str:
    """把上下文对象压缩为字符串（截断防超长）。"""
    import json

    if value is None:
        return "无"
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:limit]

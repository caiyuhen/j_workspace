"""任务：查询 / 生成 / 完成。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.adapters.ooh.provider import PatientDataProvider
from app.db import get_db
from app.deps import get_current_patient, get_llm, get_provider
from app.models.patient import Patient
from app.schemas.common import ok
from app.services.plan_service import PlanService
from app.services.task_service import TaskService

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class CompleteRequest(BaseModel):
    value: float | None = None
    feedback: dict | None = None


def _blocked_payload(display_plan) -> dict:
    """无「已确认计划」时的统一阻塞响应：任务区不可用。"""
    return {
        "blocked": True,
        "reason": "PLAN_PENDING_CONFIRMATION" if display_plan else "NO_PLAN",
        "planId": display_plan.id if display_plan else None,
        "planConfirmation": display_plan.confirmation if display_plan else None,
        "needGenerate": False,
        "tasks": [],
    }


@router.get("")
def list_tasks(
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    service_plan = PlanService(db, llm, provider)
    plan = service_plan.get_active_plan(patient.id)
    if plan is None:
        return ok(_blocked_payload(service_plan.get_valid_plan(patient.id)))
    service = TaskService(db, llm)
    tasks = service.list_by_plan(patient.id, plan.id)
    need = service.need_regenerate(patient.id, plan.id)
    return ok({"needGenerate": need, "tasks": [TaskService.to_summary(t) for t in tasks]})


@router.post("/generate")
def generate_tasks(
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    service_plan = PlanService(db, llm, provider)
    plan = service_plan.get_active_plan(patient.id)
    if plan is None:
        return ok(_blocked_payload(service_plan.get_valid_plan(patient.id)))
    tasks = TaskService(db, llm).generate(patient.id, plan)
    return ok({"tasks": [TaskService.to_summary(t) for t in tasks]})


@router.post("/{task_id}/complete")
def complete_task(
    task_id: int,
    payload: CompleteRequest,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    service = TaskService(db, llm)
    try:
        completion = service.complete(task_id, value=payload.value, feedback=payload.feedback)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ok(
        {
            "id": completion.id,
            "taskId": completion.task_id,
            "completedAt": completion.completed_at.isoformat()
            if completion.completed_at
            else None,
            "value": completion.value,
        }
    )

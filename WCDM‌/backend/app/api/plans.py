"""健康管理计划：查询（无则生成）、重新生成（流式进度）、详情、待确认列表、人工确认回调。"""
from __future__ import annotations

import json
import queue
import threading
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.adapters.ooh.provider import PatientDataProvider
from app.db import SessionLocal, get_db
from app.deps import get_current_patient, get_llm, get_provider, require_internal_key
from app.models.patient import Patient
from app.models.plan import HealthPlan
from app.schemas.common import ok
from app.services.plan_service import PlanService

router = APIRouter(prefix="/api/plans", tags=["plans"])

# 患者级生成互斥：同一患者同一时刻只允许一个生成/重新生成任务在跑
_inflight_lock = threading.Lock()
_inflight_patients: set[int] = set()


def _acquire_inflight(patient_id: int) -> bool:
    """占用患者级生成锁；已有任务在跑则返回 False。"""
    with _inflight_lock:
        if patient_id in _inflight_patients:
            return False
        _inflight_patients.add(patient_id)
        return True


def _release_inflight(patient_id: int) -> None:
    """释放患者级生成锁（正常结束与异常退出均需调用）。"""
    with _inflight_lock:
        _inflight_patients.discard(patient_id)


class ConfirmRequest(BaseModel):
    decision: str  # CONFIRMED / REJECTED
    reviewer: str | None = None
    comment: str | None = None


def _sse(event: dict) -> str:
    return f"event: {event['event']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _stream_plan_job(
    *,
    patient_id: int,
    ooh_patient_id: int | None,
    llm: LlmClient,
    provider: PatientDataProvider,
    action: str,
) -> StreamingResponse:
    """把计划生成任务包成统一的 SSE 流。"""

    def event_stream() -> Iterator[str]:
        # 患者级互斥：同一患者已有任务在跑时直接拒绝，避免并发写入多份计划
        if not _acquire_inflight(patient_id):
            yield _sse(
                {"event": "error", "data": {"message": "该患者的计划生成任务正在进行中，请稍后重试"}}
            )
            return

        cancelled = threading.Event()
        events: queue.Queue[dict | None] = queue.Queue()

        def worker() -> None:
            try:
                with SessionLocal() as session:
                    service = PlanService(
                        session,
                        llm,
                        provider,
                        on_stage=lambda entry: events.put({"event": "stage", "data": entry}),
                        should_cancel=cancelled.is_set,
                    )
                    if action == "generate":
                        plan = service.get_or_generate(
                            patient_id, {"patientId": ooh_patient_id}
                        )
                    else:
                        plan = service.regenerate(
                            patient_id, {"patientId": ooh_patient_id}
                        )
                    events.put({"event": "done", "data": PlanService.to_detail(plan)})
            except Exception as exc:  # noqa: BLE001  异常转成 error 事件推给前端
                events.put({"event": "error", "data": {"message": str(exc)}})
            finally:
                events.put(None)

        threading.Thread(target=worker, daemon=True).start()
        try:
            yield _sse({"event": "start", "data": {"patientId": patient_id}})
            while True:
                try:
                    item = events.get(timeout=10)
                except queue.Empty:
                    yield _sse({"event": "heartbeat", "data": {"patientId": patient_id}})
                    continue
                if item is None:
                    break
                yield _sse(item)
        finally:
            # 前台断开或正常结束：置取消标志并释放互斥锁
            cancelled.set()
            _release_inflight(patient_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/latest")
def latest_plan(
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    service = PlanService(db, None, None)
    plan = service.get_valid_plan(patient.id)
    if plan is None:
        raise HTTPException(status_code=404, detail="计划不存在")
    return ok(PlanService.to_detail(plan))


@router.post("/generate")
def generate_plan(
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    service = PlanService(db, llm, provider)
    plan = service.get_or_generate(patient.id, {"patientId": patient.ooh_patient_id})
    return ok(PlanService.to_detail(plan))


@router.post("/generate/stream")
def generate_plan_stream(
    patient: Patient = Depends(get_current_patient),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> StreamingResponse:
    """首次生成（SSE 流式）：无计划时逐步推送五个环节进度。"""
    return _stream_plan_job(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        llm=llm,
        provider=provider,
        action="generate",
    )


@router.post("/regenerate")
def regenerate_plan(
    patient: Patient = Depends(get_current_patient),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> StreamingResponse:
    """重新生成（SSE 流式）：归档当前计划后重跑五个环节，逐步推送进度。"""
    return _stream_plan_job(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        llm=llm,
        provider=provider,
        action="regenerate",
    )


@router.get("/pending", dependencies=[Depends(require_internal_key)])
def pending_plans(limit: int = 100, db: Session = Depends(get_db)) -> dict:
    """待医护确认的计划列表（供外部医护系统拉取）。"""
    rows = PlanService(db, None).pending_plans(limit=limit)
    return ok([PlanService.to_summary(p) for p in rows])


@router.post("/{plan_id}/confirm", dependencies=[Depends(require_internal_key)])
def confirm_plan(
    plan_id: int,
    payload: ConfirmRequest,
    db: Session = Depends(get_db),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    """人工确认回调：确认后计划生效；驳回则归档旧版并带意见重生成。

    REJECTED 时 data 为**新生成的草稿计划**，原计划状态见 rejectedPlanId。
    """
    service = PlanService(db, llm, provider)
    try:
        plan = service.confirm(
            plan_id,
            payload.decision,
            reviewer=payload.reviewer,
            comment=payload.comment,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    data = PlanService.to_detail(plan)
    if payload.decision == "REJECTED":
        data["rejectedPlanId"] = plan_id
    return ok(data)


@router.get("/{plan_id}")
def plan_detail(
    plan_id: int,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    plan = db.get(HealthPlan, plan_id)
    if plan is None or plan.patient_id != patient.id:
        raise HTTPException(status_code=404, detail="计划不存在")
    return ok(PlanService.to_detail(plan))

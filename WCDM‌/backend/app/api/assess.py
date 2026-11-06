"""七维评估与图表。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_patient
from app.models.assessment import Assessment
from app.models.patient import Patient
from app.schemas.common import fail, ok
from app.services.assess_service import AssessService
from app.services.chart_service import ChartService

router = APIRouter(prefix="/api/assess", tags=["assess"])


@router.post("/evaluate")
def evaluate(
    period: str = "weekly",
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    from app.services.plan_service import PlanService

    service_plan = PlanService(db, None)
    plan = service_plan.get_active_plan(patient.id)
    if plan is None:
        display = service_plan.get_valid_plan(patient.id)
        reason = "计划待医护确认后方可评估" if display else "尚无健康管理计划，暂不可评估"
        return fail(4090, reason, {"reason": "PLAN_PENDING_CONFIRMATION" if display else "NO_PLAN"})
    assessment = AssessService(db).evaluate(patient.id, plan.id, period=period)
    return ok(AssessService.to_dict(assessment))


@router.get("/history")
def history(
    limit: int = 20,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    rows = AssessService(db).history(patient.id, limit=limit)
    return ok([AssessService.to_dict(a) for a in rows])


@router.get("/{assessment_id}/chart")
def chart(
    assessment_id: int,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None or assessment.patient_id != patient.id:
        raise HTTPException(status_code=404, detail="评估不存在")
    chart_service = ChartService(db)
    history_rows = AssessService(db).history(patient.id, limit=20)
    return ok(
        {
            "assessment": AssessService.to_dict(assessment),
            "charts": {
                "radar": chart_service.radar_option(assessment),
                "completion": chart_service.completion_option(assessment),
                "trend": chart_service.trend_option(history_rows),
            },
        }
    )

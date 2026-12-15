"""
健康管理计划服务：

- 把 Agent 生成的五区块计划写入本地 health_plan 主表 + 8 张子表
  （plan_goal / plan_goal_target / plan_baseline_metric / plan_diagnosis /
   plan_lifestyle / plan_nutrition_rule / plan_exercise /
   plan_predictive_intervention）
- 调用 OOH healthPlan/save 回推，并回写 ooh_plan_id
本地落库与 OOH 回推在同一事务边界内：先落库拿到 plan.id，再回推 OOH；
OOH 失败不回滚本地计划，仅在 validation_log 标记，供后续补偿重推。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.adapters.ooh.client import OOHClient
from app.db.models import (
    HealthPlan,
    PlanBaselineMetric,
    PlanDiagnosis,
    PlanExercise,
    PlanGoal,
    PlanGoalTarget,
    PlanLifestyle,
    PlanNutritionRule,
    PlanPredictiveIntervention,
)

logger = logging.getLogger(__name__)

_PHASE_CN2EN = {
    "短期": "SHORT_TERM",
    "中短期": "MID_SHORT_TERM",
    "中长期": "MID_LONG_TERM",
    "长期": "LONG_TERM",
}
_PHASE_KEYS = ("shortTerm", "midShortTerm", "midLongTerm", "longTerm")


def _phase_enum(value: Optional[str], default: str = "SHORT_TERM") -> str:
    if not value:
        return default
    return _PHASE_CN2EN.get(value, value if value in _PHASE_CN2EN.values() else default)


def _clip(value: Any, max_len: int) -> Optional[str]:
    """按数据库实际 varchar 列长截断 LLM 自由文本，避免 StringDataRightTruncation。

    ORM 模型的 String 长度与线上表结构存在漂移（如 rule 模型 256、实际 64），
    表结构不可改，故在写入前统一按实际列长兜底，超长内容仍完整保留在 plan_content JSONB。
    """
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= max_len else text[:max_len]


def save_plan(
    db: Session,
    patient_pk: int,
    ooh_patient_id: int,
    plan_content: Dict[str, Any],
    trace_id: str,
    ooh: Optional[OOHClient] = None,
) -> HealthPlan:
    meta = plan_content.get("planMeta", {}) or {}
    assessment = plan_content.get("basicHealthAssessment", {}) or {}
    goals_block = plan_content.get("goalSettingSMART", {}) or {}
    execution = plan_content.get("coreExecutionPlan", {}) or {}

    now = datetime.now()
    plan = HealthPlan(
        patient_id=patient_pk,
        ooh_patient_id=ooh_patient_id,
        title=meta.get("title") or f"{ooh_patient_id} 健康管理计划",
        status="DRAFT",
        confirmation="PENDING",
        version="v1",
        note=meta.get("note"),
        recent_trend=assessment.get("baselineMetrics", {}).get("recentTrend"),
        risk_identification=assessment.get("riskIdentification"),
        disease_intervention=execution.get("diseaseIntervention"),
        psychology_routine=execution.get("psychologyAndRoutine"),
        tracking_adjustment=plan_content.get("trackingAndAdjustment"),
        plan_content=plan_content,
        source="agent",
        valid_from=now,
        valid_to=now + timedelta(days=365),
        validation_log={"trace_id": trace_id, "validated_at": now.isoformat(),
                        "ooh_push": "pending"},
        stage_log=[{"stage": "agent_generated", "trace_id": trace_id, "at": now.isoformat()}],
    )
    db.add(plan)
    db.flush()  # 拿到 plan.id

    _persist_subtables(db, plan.id, plan_content)
    db.flush()

    # 回推 OOH
    if ooh is not None:
        try:
            ooh_plan_id = ooh.save_plan(ooh_patient_id, plan_content)
            plan.ooh_plan_id = ooh_plan_id
            plan.validation_log = {**(plan.validation_log or {}),
                                   "ooh_push": "success", "ooh_plan_id": ooh_plan_id}
            plan.stage_log = (plan.stage_log or []) + [
                {"stage": "ooh_saved", "ooh_plan_id": ooh_plan_id, "at": datetime.now().isoformat()}
            ]
            logger.info("计划已回推 OOH，ooh_plan_id=%s", ooh_plan_id)
        except Exception as e:
            logger.warning("OOH 计划回推失败（本地计划保留）: %s", e)
            plan.validation_log = {**(plan.validation_log or {}),
                                   "ooh_push": "failed", "ooh_error": str(e)[:300]}

    db.commit()
    db.refresh(plan)
    return plan


def _persist_subtables(db: Session, plan_id: int, plan_content: Dict[str, Any]) -> None:
    assessment = plan_content.get("basicHealthAssessment", {}) or {}
    goals_block = plan_content.get("goalSettingSMART", {}) or {}
    execution = plan_content.get("coreExecutionPlan", {}) or {}

    # 1) 基线指标
    for code, metric in (assessment.get("baselineMetrics", {}) or {}).items():
        if not isinstance(metric, dict):
            continue
        db.add(PlanBaselineMetric(
            plan_id=plan_id,
            code=_clip(metric.get("code") or code, 32),
            name=_clip(metric.get("name") or code, 64),
            value=metric.get("value"),
            unit=_clip(metric.get("unit"), 16),
            reference_low=_clip(metric.get("referenceLow"), 16),
            reference_up=_clip(metric.get("referenceUp"), 16),
            status=_clip(metric.get("status"), 16),
            systolic=metric.get("systolic"),
            diastolic=metric.get("diastolic"),
        ))

    # 2) 诊断
    for d in assessment.get("diagnoses", []) or []:
        if isinstance(d, dict) and d.get("disease"):
            db.add(PlanDiagnosis(plan_id=plan_id,
                                 disease=_clip(d["disease"], 128), detail=d.get("detail")))

    # 3) 生活方式
    for ls in assessment.get("lifestyleInventory", []) or []:
        if isinstance(ls, dict) and ls.get("category"):
            db.add(PlanLifestyle(
                plan_id=plan_id, category=_clip(ls["category"], 32),
                finding=ls.get("finding"), issue=ls.get("issue"),
            ))

    # 4) 目标 + 目标靶值（四期）
    for phase_key in _PHASE_KEYS:
        phase_obj = goals_block.get(phase_key)
        if not isinstance(phase_obj, dict):
            continue
        phase_enum = _phase_enum(phase_obj.get("phase"))
        for g in phase_obj.get("goals", []) or []:
            if not isinstance(g, dict):
                continue
            goal = PlanGoal(
                plan_id=plan_id,
                goal_code=_clip(
                    g.get("goalCode") or g.get("goal_code") or f"{phase_key}-{id(g)}", 16),
                phase=g.get("phase") if g.get("phase") in _PHASE_CN2EN.values() else phase_enum,
                period=_clip(phase_obj.get("period"), 32),
                type=_clip(g.get("type", "BEHAVIORAL"), 16),
                category=_clip(g.get("category"), 32),
                description=g.get("description"),
            )
            db.add(goal)
            db.flush()
            for t in g.get("targets", []) or []:
                if isinstance(t, dict):
                    db.add(PlanGoalTarget(
                        goal_id=goal.id, metric=_clip(t.get("metric", ""), 64),
                        code=_clip(t.get("code"), 32),
                        operator=_clip(t.get("operator"), 8),
                        value=t.get("value"), unit=_clip(t.get("unit"), 16),
                    ))

    # 5) 营养规则
    nutrition = execution.get("nutritionManagement", {}) or {}
    for r in nutrition.get("rules", []) or []:
        if isinstance(r, dict) and r.get("item"):
            db.add(PlanNutritionRule(
                plan_id=plan_id, item=_clip(r["item"], 64), rule=_clip(r.get("rule"), 64),
                operator=_clip(r.get("operator"), 8),
                value=r.get("value"), unit=_clip(r.get("unit"), 16),
            ))

    # 6) 运动方案
    ex = execution.get("exercisePlan")
    if isinstance(ex, dict):
        db.add(PlanExercise(
            plan_id=plan_id, module=_clip(ex.get("module"), 32),
            type=_clip(ex.get("type"), 32),
            timing=_clip(ex.get("timing"), 32),
            frequency=_clip(ex.get("frequency"), 32),
            duration_min=ex.get("durationMin"),
            split_option=_clip(ex.get("splitOption"), 64),
        ))

    # 7) 预测性干预
    for pi in execution.get("predictiveIntervention", []) or []:
        if isinstance(pi, dict) and pi.get("type"):
            db.add(PlanPredictiveIntervention(
                plan_id=plan_id, type=_clip(pi["type"], 64), action=pi.get("action"),
            ))


def get_latest_plan(db: Session, patient_pk: int) -> Optional[HealthPlan]:
    return (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient_pk)
        .order_by(HealthPlan.id.desc())
        .first()
    )

"""疾病感知的多维评估。

维度集由患者疾病标签动态决定：基础集（通用生活方式维度）⊕ 疾病增量集；
权重按当前维度集归一化，空维度按中性分 60 计入。

数据来源：周期内 task_completion 与 task 表；按维度聚合完成率，加权求和后分级。
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.models.assessment import Assessment
from app.models.patient import Patient
from app.models.task import Task, TaskCompletion
from app.services.disease_profile import CATEGORY_RULES, resolve_dimensions

_LEVELS = [(90, "优"), (75, "良"), (60, "中"), (0, "差")]


def map_dimension(category: str, dimensions: Sequence[str] | None = None) -> str | None:
    """把任务分类映射到评估维度之一。

    dimensions 给定时只在该维度集内匹配（疾病档案裁剪）；否则使用全量规则。
    """
    if not category:
        return None
    text = category.lower()
    allowed = set(dimensions) if dimensions is not None else None
    for keywords, dimension in CATEGORY_RULES:
        if allowed is not None and dimension not in allowed:
            continue
        for kw in keywords:
            if kw in text or kw in category:
                return dimension
    return None


def level_of(score: float) -> str:
    for threshold, label in _LEVELS:
        if score >= threshold:
            return label
    return "差"


def _period_start(period: str, now: datetime) -> datetime:
    if period == "daily":
        return now - timedelta(days=1)
    if period == "monthly":
        return now - timedelta(days=30)
    return now - timedelta(days=7)  # weekly 默认


class AssessService:
    def __init__(self, db: Session, llm: LlmClient | None = None):
        self.db = db
        self.llm = llm

    # ---------- 评估 ----------
    def evaluate(
        self,
        patient_id: int,
        plan_id: int | None = None,
        period: str = "weekly",
        period_key: str | None = None,
        now: datetime | None = None,
    ) -> Assessment:
        now = now or datetime.now(timezone.utc)
        start = _period_start(period, now)

        dimensions_def = resolve_dimensions(self._patient_diseases(patient_id))
        allowed = [name for name, _ in dimensions_def]

        tasks = self._tasks(patient_id, plan_id)
        done_ids = self._completed_task_ids(patient_id, start, now)

        dimensions: list[dict] = []
        total = 0.0
        total_weight = 0.0
        for name, weight in dimensions_def:
            grouped = [t for t in tasks if map_dimension(t.category, allowed) == name]
            total_cnt = len(grouped)
            done_cnt = sum(1 for t in grouped if t.id in done_ids)
            score = round(done_cnt / total_cnt * 100, 1) if total_cnt else 60.0
            dimensions.append(
                {
                    "dimension": name,
                    "score": score,
                    "weight": weight,
                    "total": total_cnt,
                    "completed": done_cnt,
                    "detail": "无相关任务，按中性分计入" if total_cnt == 0 else (
                        f"完成 {done_cnt}/{total_cnt}"
                    ),
                }
            )
            total += score * weight
            total_weight += weight

        total_score = round(total / total_weight, 1) if total_weight else 0.0
        level = level_of(total_score)

        assessment = Assessment(
            patient_id=patient_id,
            plan_id=plan_id,
            period=period,
            period_key=period_key or now.strftime("%Y%m%d"),
            dimensions=dimensions,
            total_score=total_score,
            level=level,
            generated_at=now,
        )
        self.db.add(assessment)
        self.db.commit()
        self.db.refresh(assessment)
        return assessment

    def history(self, patient_id: int, limit: int = 20) -> list[Assessment]:
        stmt = (
            select(Assessment)
            .where(Assessment.patient_id == patient_id)
            .order_by(Assessment.generated_at.desc(), Assessment.id.desc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars().all())

    # ---------- 辅助 ----------
    def _patient_diseases(self, patient_id: int) -> list[str] | None:
        return self.db.execute(
            select(Patient.diseases).where(Patient.id == patient_id)
        ).scalar_one_or_none()

    def _tasks(self, patient_id: int, plan_id: int | None) -> list[Task]:
        stmt = select(Task).where(Task.patient_id == patient_id)
        if plan_id is not None:
            stmt = stmt.where(Task.plan_id == plan_id)
        return list(self.db.execute(stmt).scalars().all())

    def _completed_task_ids(
        self, patient_id: int, start: datetime, end: datetime
    ) -> set[int]:
        stmt = select(TaskCompletion.task_id).where(
            TaskCompletion.patient_id == patient_id,
            TaskCompletion.completed_at >= start,
            TaskCompletion.completed_at <= end,
        )
        return {row[0] for row in self.db.execute(stmt).all()}

    # ---------- 序列化 ----------
    @staticmethod
    def to_dict(assessment: Assessment) -> dict:
        return {
            "id": assessment.id,
            "patientId": assessment.patient_id,
            "planId": assessment.plan_id,
            "period": assessment.period,
            "dimensions": assessment.dimensions,
            "totalScore": assessment.total_score,
            "level": assessment.level,
            "generatedAt": assessment.generated_at.isoformat()
            if assessment.generated_at
            else None,
        }

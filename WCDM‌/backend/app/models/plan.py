"""健康管理计划：主表 + 8 张可查询子表。

主表保存叙述性 JSON 列（风险识别/疾病干预/心理与作息/追踪与调整）与完整原始 JSON；
子表保存可统计的结构化数据（基线指标/诊断/生活方式/目标/目标靶值/营养规则/运动方案/预测性干预）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, JSONType
from app.models.base import TimestampMixin


class HealthPlan(Base, TimestampMixin):
    __tablename__ = "health_plan"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patient.id", ondelete="CASCADE"), index=True
    )
    ooh_patient_id: Mapped[int] = mapped_column(Integer, index=True)
    studio_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    title: Mapped[str] = mapped_column(String(255), default="健康管理计划")
    status: Mapped[str] = mapped_column(String(16), default="DRAFT", index=True)  # DRAFT/CONFIRMED/ACTIVE/ARCHIVED
    confirmation: Mapped[str] = mapped_column(String(16), default="PENDING")  # PENDING/CONFIRMED/REJECTED
    version: Mapped[str] = mapped_column(String(32), default="draft")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    recent_trend: Mapped[str | None] = mapped_column(Text, nullable=True)

    # 叙述性 JSON 列
    risk_identification: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    disease_intervention: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    psychology_routine: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    tracking_adjustment: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    # 完整原始 JSON（可追溯）
    plan_content: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    # LOOP 校验追溯：[{"attempt": 1, "issues": [...]}, ...]
    validation_log: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    # 分阶段流水线追溯：[{"stage","attempt","status","issues","summary"}, ...]
    stage_log: Mapped[list | None] = mapped_column(JSONType, nullable=True)

    source: Mapped[str] = mapped_column(String(16), default="agent")  # agent / ooh
    ooh_plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    baseline_metrics: Mapped[list["PlanBaselineMetric"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    diagnoses: Mapped[list["PlanDiagnosis"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    lifestyles: Mapped[list["PlanLifestyle"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    goals: Mapped[list["PlanGoal"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    nutrition_rules: Mapped[list["PlanNutritionRule"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    exercises: Mapped[list["PlanExercise"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    predictive_interventions: Mapped[list["PlanPredictiveIntervention"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )


class PlanBaselineMetric(Base):
    __tablename__ = "plan_baseline_metric"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(64))
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reference_low: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reference_up: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    systolic: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diastolic: Mapped[int | None] = mapped_column(Integer, nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="baseline_metrics")


class PlanDiagnosis(Base):
    __tablename__ = "plan_diagnosis"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    disease: Mapped[str] = mapped_column(String(128))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="diagnoses")


class PlanLifestyle(Base):
    __tablename__ = "plan_lifestyle"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(32))
    finding: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue: Mapped[str | None] = mapped_column(Text, nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="lifestyles")


class PlanGoal(Base):
    __tablename__ = "plan_goal"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    goal_code: Mapped[str] = mapped_column(String(16), index=True)
    phase: Mapped[str] = mapped_column(String(24))  # SHORT_TERM/MID_SHORT_TERM/MID_LONG_TERM/LONG_TERM
    period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    type: Mapped[str] = mapped_column(String(16))  # BEHAVIORAL/MEASURABLE/SCREENING
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="goals")
    targets: Mapped[list["PlanGoalTarget"]] = relationship(
        back_populates="goal", cascade="all, delete-orphan"
    )


class PlanGoalTarget(Base):
    __tablename__ = "plan_goal_target"

    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("plan_goal.id", ondelete="CASCADE"), index=True)
    metric: Mapped[str] = mapped_column(String(64))
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(8), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)

    goal: Mapped[PlanGoal] = relationship(back_populates="targets")


class PlanNutritionRule(Base):
    __tablename__ = "plan_nutrition_rule"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    item: Mapped[str] = mapped_column(String(64))
    rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(8), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="nutrition_rules")


class PlanExercise(Base):
    __tablename__ = "plan_exercise"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    module: Mapped[str | None] = mapped_column(String(32), nullable=True)
    type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    timing: Mapped[str | None] = mapped_column(String(32), nullable=True)
    frequency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    split_option: Mapped[str | None] = mapped_column(String(64), nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="exercises")


class PlanPredictiveIntervention(Base):
    __tablename__ = "plan_predictive_intervention"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(64))
    action: Mapped[str | None] = mapped_column(Text, nullable=True)

    plan: Mapped[HealthPlan] = relationship(back_populates="predictive_interventions")

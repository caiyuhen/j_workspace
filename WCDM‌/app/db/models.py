"""
ORM 模型：严格映射既有 wcdm 库的实际表结构（列名/类型不可改）。
alembic_version 为迁移版本表，不做 ORM 映射。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

# 时间戳统一由数据库 now() 默认。必须用工厂函数：mapped_column 实例不能跨表复用。
def ts_created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)


def ts_updated() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), server_default=text("now()"), onupdate=text("now()"), nullable=False
    )


class Patient(Base):
    __tablename__ = "patient"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ooh_patient_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True, unique=True)
    phone: Mapped[Optional[str]] = mapped_column(String(64))
    open_id: Mapped[Optional[str]] = mapped_column(String(128))
    name: Mapped[Optional[str]] = mapped_column(String(128))
    diseases: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class OOHMeasuredFact(Base):
    """身份校验通过的 OOH 原始实测值；fact_key 对应计划基线中的来源证据。"""
    __tablename__ = "ooh_measured_fact"
    __table_args__ = (
        UniqueConstraint(
            "ooh_patient_id", "trace_id", "fact_key",
            name="uq_ooh_measured_fact_trace_key",
        ),
        Index("ix_ooh_measured_fact_patient_code", "patient_id", "norm_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id"), nullable=False, index=True)
    ooh_patient_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    fact_key: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_path: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    norm_code: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    unit: Mapped[Optional[str]] = mapped_column(Text)
    measured_at: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = ts_created()


class HealthPlan(Base):
    __tablename__ = "health_plan"
    __table_args__ = (
        Index(
            "uq_health_plan_active_patient",
            "patient_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "uq_health_plan_patient_trace",
            "patient_id",
            text("(validation_log->>'trace_id')"),
            unique=True,
            postgresql_where=text("validation_log->>'trace_id' IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    ooh_patient_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    studio_id: Mapped[Optional[int]] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)          # DRAFT/CONFIRMED/ACTIVE/ARCHIVED
    confirmation: Mapped[str] = mapped_column(String(32), nullable=False)                # PENDING/CONFIRMED/REJECTED
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    recent_trend: Mapped[Optional[str]] = mapped_column(Text)
    risk_identification: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    disease_intervention: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    psychology_routine: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    tracking_adjustment: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    plan_content: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    source: Mapped[str] = mapped_column(String(32), nullable=False)                       # AI_AGENT 等
    ooh_plan_id: Mapped[Optional[int]] = mapped_column(Integer)
    task_id: Mapped[Optional[str]] = mapped_column(String(64), comment="OOH 管理计划生成任务 ID")
    valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    validation_log: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    stage_log: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()

    tasks: Mapped[list["Task"]] = relationship(back_populates="plan")
    goals: Mapped[list["PlanGoal"]] = relationship(back_populates="plan")


class Task(Base):
    __tablename__ = "task"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    task_code: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text)
    phase: Mapped[str] = mapped_column(String(32), nullable=False)                         # SHORT_TERM 等
    goal_code: Mapped[Optional[str]] = mapped_column(String(64))
    frequency: Mapped[Optional[str]] = mapped_column(String(64))
    target: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    is_must: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)            # PENDING/DONE/SKIPPED
    period_key: Mapped[str] = mapped_column(String(32), nullable=False, index=True)        # 如 2026-11-13
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()

    plan: Mapped[HealthPlan] = relationship(back_populates="tasks")


class Conversation(Base):
    __tablename__ = "conversation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    title: Mapped[Optional[str]] = mapped_column(String(256))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()

    messages: Mapped[list["Message"]] = relationship(back_populates="conversation")


class Message(Base):
    __tablename__ = "message"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("conversation.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)                          # user/assistant/tool/system
    content: Mapped[Optional[str]] = mapped_column(Text)
    tool_calls: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    rag_meta: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class PlanGoal(Base):
    __tablename__ = "plan_goal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    goal_code: Mapped[str] = mapped_column(String(64), nullable=False)
    phase: Mapped[str] = mapped_column(String(32), nullable=False, index=True)             # SHORT_TERM/MID_TERM/LONG_TERM
    period: Mapped[Optional[str]] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(32), nullable=False)                          # BEHAVIORAL/MEASURABLE/SCREENING
    category: Mapped[Optional[str]] = mapped_column(String(64))
    description: Mapped[Optional[str]] = mapped_column(Text)

    plan: Mapped[HealthPlan] = relationship(back_populates="goals")
    targets: Mapped[list["PlanGoalTarget"]] = relationship()


class PlanGoalTarget(Base):
    __tablename__ = "plan_goal_target"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    goal_id: Mapped[int] = mapped_column(Integer, ForeignKey("plan_goal.id"), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[Optional[str]] = mapped_column(String(64))
    operator: Mapped[Optional[str]] = mapped_column(String(16))
    value: Mapped[Optional[float]] = mapped_column(Float)
    unit: Mapped[Optional[str]] = mapped_column(String(32))


class PlanBaselineMetric(Base):
    __tablename__ = "plan_baseline_metric"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[Optional[float]] = mapped_column(Float)
    unit: Mapped[Optional[str]] = mapped_column(String(32))
    reference_low: Mapped[Optional[str]] = mapped_column(String(32))
    reference_up: Mapped[Optional[str]] = mapped_column(String(32))
    status: Mapped[Optional[str]] = mapped_column(String(32))
    systolic: Mapped[Optional[float]] = mapped_column(Float)
    diastolic: Mapped[Optional[float]] = mapped_column(Float)


class PlanDiagnosis(Base):
    __tablename__ = "plan_diagnosis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    disease: Mapped[str] = mapped_column(String(128), nullable=False)
    detail: Mapped[Optional[str]] = mapped_column(Text)


class PlanExercise(Base):
    __tablename__ = "plan_exercise"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    module: Mapped[Optional[str]] = mapped_column(String(64))
    type: Mapped[Optional[str]] = mapped_column(String(64))
    timing: Mapped[Optional[str]] = mapped_column(String(64))
    frequency: Mapped[Optional[str]] = mapped_column(String(64))
    duration_min: Mapped[Optional[int]] = mapped_column(Integer)
    split_option: Mapped[Optional[str]] = mapped_column(String(64))


class PlanLifestyle(Base):
    __tablename__ = "plan_lifestyle"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    finding: Mapped[Optional[str]] = mapped_column(Text)
    issue: Mapped[Optional[str]] = mapped_column(Text)


class PlanNutritionRule(Base):
    __tablename__ = "plan_nutrition_rule"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    item: Mapped[str] = mapped_column(String(128), nullable=False)
    rule: Mapped[Optional[str]] = mapped_column(String(256))
    operator: Mapped[Optional[str]] = mapped_column(String(16))
    value: Mapped[Optional[float]] = mapped_column(Float)
    unit: Mapped[Optional[str]] = mapped_column(String(32))


class PlanPredictiveIntervention(Base):
    __tablename__ = "plan_predictive_intervention"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[Optional[str]] = mapped_column(Text)


class Assessment(Base):
    __tablename__ = "assessment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    plan_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("health_plan.id"))
    period: Mapped[str] = mapped_column(String(32), nullable=False)
    period_key: Mapped[Optional[str]] = mapped_column(String(32))
    dimensions: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    total_score: Mapped[Optional[float]] = mapped_column(Float)
    level: Mapped[Optional[str]] = mapped_column(String(32))
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class Attachment(Base):
    __tablename__ = "attachment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    conversation_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("conversation.id"))
    file_name: Mapped[str] = mapped_column(String(256), nullable=False)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size: Mapped[Optional[int]] = mapped_column(Integer)
    content_type: Mapped[Optional[str]] = mapped_column(String(128))
    kb_namespace: Mapped[Optional[str]] = mapped_column(String(128))
    rag_ready: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    index_job_id: Mapped[Optional[str]] = mapped_column(String(128))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class AuditLog(Base):
    """Hook+Loop 编排过程的审计日志（身份守卫/校验/重试等）。"""
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    patient_id: Mapped[Optional[int]] = mapped_column(Integer, index=True)
    hook: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    detail: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class PromptTemplate(Base):
    __tablename__ = "prompt_template"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scene: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    variables: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class TaskCompletion(Base):
    __tablename__ = "task_completion"
    __table_args__ = (
        UniqueConstraint("task_id", "checkin_date", name="uq_task_completion_task_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("task.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    checkin_date: Mapped[Optional[str]] = mapped_column(String(10), index=True)
    value: Mapped[Optional[float]] = mapped_column(Float)
    feedback: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


# ============================ 量表任务模块（标准量表库 / 绑定 / 提交） ============================
class ScaleDefinition(Base):
    """标准量表库：本地内置 + LLM 检索标准量表后沉淀复用。schema 存完整题目与计分规则。"""
    __tablename__ = "scale_definition"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)     # HADS / PSQI / SYMPTOM
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False, default="1.0")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="SEED")             # SEED 内置 / LLM 检索沉淀
    dimension: Mapped[str] = mapped_column(String(64), nullable=False, index=True)              # 适配主任务维度，如 心理作息 / 监测
    description: Mapped[Optional[str]] = mapped_column(Text)
    # schema: {questions:[{code,title,type,required,options:[{label,value}]}], score:{...}, levels:[{min,max,label,advice}]}
    schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    review_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="APPROVED", server_default=text("'APPROVED'"), index=True
    )
    schema_hash: Mapped[Optional[str]] = mapped_column(String(64))
    reviewed_schema_hash: Mapped[Optional[str]] = mapped_column(String(64))
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(128))
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class ScaleReviewAudit(Base):
    """量表临床审核审计：每次通过/驳回均保留审核人、时间及对应 schema 版本与哈希。"""
    __tablename__ = "scale_review_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scale_definition.id"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(128), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    schema_version: Mapped[str] = mapped_column(String(32), nullable=False)
    schema_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = ts_created()


class ScaleBinding(Base):
    """主管理任务与量表的必填关联；监测表按日、普通量表按任务周期绑定。"""
    __tablename__ = "scale_binding"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "scale_id", "period_key", name="uq_scale_binding_task_scale_period"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("task.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    plan_id: Mapped[int] = mapped_column(Integer, ForeignKey("health_plan.id"), nullable=False, index=True)
    scale_id: Mapped[int] = mapped_column(Integer, ForeignKey("scale_definition.id"), nullable=False)
    scale_code: Mapped[str] = mapped_column(String(64), nullable=False)
    scale_name: Mapped[str] = mapped_column(String(128), nullable=False)
    period_key: Mapped[str] = mapped_column(String(32), nullable=False)              # 对齐主任务执行周期
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING", index=True)  # PENDING/DONE
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class ScaleSubmission(Base):
    """量表作答提交：DRAFT 保存填写进度，SUBMITTED 为最终提交；(binding) 唯一约束拦截重复提交。"""
    __tablename__ = "scale_submission"
    __table_args__ = (
        UniqueConstraint("binding_id", name="uq_scale_submission_binding"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    binding_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scale_binding.id"), nullable=False, index=True
    )
    task_id: Mapped[int] = mapped_column(Integer, ForeignKey("task.id"), nullable=False, index=True)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("patient.id"), nullable=False, index=True)
    scale_id: Mapped[int] = mapped_column(Integer, ForeignKey("scale_definition.id"), nullable=False)
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)  # {question_code: value}
    total_score: Mapped[Optional[float]] = mapped_column(Float)
    level: Mapped[Optional[str]] = mapped_column(String(64))
    advice: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT", index=True)     # DRAFT/SUBMITTED
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


# ============================ 医生端：计划编辑 / 意见 / 审计 ============================
class Doctor(Base):
    """医生账号（演示阶段以「身份切换」代替登录，无密码；session 存 doctor_id）。"""
    __tablename__ = "doctor"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String(64))                 # 职称，如 主治医师
    department: Mapped[Optional[str]] = mapped_column(String(128))           # 科室
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class PlanDoctor(Base):
    """计划与医生的负责/授权关系：仅 OWNER（负责医生）或 AUTHORIZED（授权医生）可编辑。"""
    __tablename__ = "plan_doctor"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("health_plan.id"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("doctor.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="AUTHORIZED")  # OWNER/AUTHORIZED
    created_at: Mapped[datetime] = ts_created()


class PlanRevision(Base):
    """医生对计划的编辑修订：DRAFT 草稿 / PUBLISHED 正式发布；保留快照与字段级 diff 供追溯。"""
    __tablename__ = "plan_revision"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("health_plan.id"), nullable=False, index=True
    )
    doctor_id: Mapped[int] = mapped_column(Integer, ForeignKey("doctor.id"), nullable=False, index=True)
    doctor_name: Mapped[str] = mapped_column(String(128), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT", index=True)  # DRAFT/PUBLISHED
    # 结构化区块编辑值（饮食/运动/作息/干预/随访），仅覆盖所编辑字段
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # 富文本医生意见（已做 HTML 白名单消毒）
    opinion_html: Mapped[Optional[str]] = mapped_column(Text)
    # 字段级变更明细：[{field, label, before, after}]
    change_diff: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(JSONB)
    # 发布时的完整 plan_content 快照，用于审计与回滚比对
    content_snapshot: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


# ============================ Agent 运行留痕 / OOH 可靠投递 ============================
class AgentRun(Base):
    """一次生成请求的运行状态；同一患者的幂等键可安全重放已完成结果。"""
    __tablename__ = "agent_run"
    __table_args__ = (
        UniqueConstraint(
            "ooh_patient_id", "idempotency_key", name="uq_agent_run_patient_idempotency"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), index=True)
    ooh_patient_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    patient_id: Mapped[Optional[int]] = mapped_column(ForeignKey("patient.id"), index=True)
    plan_id: Mapped[Optional[int]] = mapped_column(ForeignKey("health_plan.id"), index=True)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="MANUAL")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RUNNING", index=True)
    stage: Mapped[Optional[str]] = mapped_column(String(32))
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    engine_result: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    result: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    error_code: Mapped[Optional[str]] = mapped_column(String(64))
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    started_at: Mapped[datetime] = ts_created()
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()


class AgentRunEvent(Base):
    """阶段事件与耗时，供失败原因、重试和 p50/p95 聚合。"""
    __tablename__ = "agent_run_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("agent_run.id"), nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    duration_ms: Mapped[Optional[float]] = mapped_column(Float)
    detail: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = ts_created()


class OohOutboxEvent(Base):
    """与本地计划同事务写入的 OOH 投递事件；失败后按指数退避重试。"""
    __tablename__ = "ooh_outbox_event"
    __table_args__ = (
        UniqueConstraint("plan_id", "operation", name="uq_ooh_outbox_plan_operation"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("health_plan.id"), nullable=False, index=True
    )
    ooh_patient_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(32), nullable=False, default="PLAN_SAVE")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), index=True
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    ooh_reference: Mapped[Optional[str]] = mapped_column(String(128))
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = ts_created()
    updated_at: Mapped[datetime] = ts_updated()

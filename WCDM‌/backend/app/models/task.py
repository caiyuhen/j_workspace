"""任务与完成记录。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, JSONType
from app.models.base import TimestampMixin


class Task(Base, TimestampMixin):
    __tablename__ = "task"
    __table_args__ = (
        UniqueConstraint("patient_id", "plan_id", "task_code", "period_key", name="uq_task_batch"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("health_plan.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id", ondelete="CASCADE"), index=True)

    task_code: Mapped[str] = mapped_column(String(32), index=True)
    category: Mapped[str] = mapped_column(String(32), index=True)  # 血糖/血压/运动/饮食/用药...
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    phase: Mapped[str] = mapped_column(String(24), default="SHORT_TERM")
    frequency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    target: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    is_must: Mapped[bool] = mapped_column(Boolean, default=False)

    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)  # PENDING/DONE/EXPIRED
    period_key: Mapped[str] = mapped_column(String(24), default="default")  # 生成批次标识，用于幂等
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    completions: Mapped[list["TaskCompletion"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )


class TaskCompletion(Base, TimestampMixin):
    __tablename__ = "task_completion"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id", ondelete="CASCADE"), index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    feedback: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    task: Mapped[Task] = relationship(back_populates="completions")

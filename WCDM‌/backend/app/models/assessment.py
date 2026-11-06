"""七维评估结果。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, JSONType
from app.models.base import TimestampMixin


class Assessment(Base, TimestampMixin):
    __tablename__ = "assessment"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    period: Mapped[str] = mapped_column(String(32), default="weekly")  # daily/weekly/monthly
    period_key: Mapped[str | None] = mapped_column(String(24), nullable=True)
    # 七维明细：[{"dimension": "血糖", "score": 80, "weight": 0.2, "detail": "..."}]
    dimensions: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    total_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    level: Mapped[str | None] = mapped_column(String(16), nullable=True)  # 优/良/中/差
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

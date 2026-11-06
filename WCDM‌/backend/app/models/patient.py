"""患者：patientId 映射（简单登录）。"""
from __future__ import annotations

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, JSONType
from app.models.base import TimestampMixin


class Patient(Base, TimestampMixin):
    __tablename__ = "patient"

    id: Mapped[int] = mapped_column(primary_key=True)
    ooh_patient_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    open_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 建档时显式选择，疾病档案 code 列表，如 ["diabetes", "hypertension"]
    diseases: Mapped[list | None] = mapped_column(JSONType, nullable=True)

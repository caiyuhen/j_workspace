"""提示词模板（含优化版本）。"""
from __future__ import annotations

from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, JSONType
from app.models.base import TimestampMixin


class PromptTemplate(Base, TimestampMixin):
    __tablename__ = "prompt_template"
    __table_args__ = (UniqueConstraint("scene", "version", name="uq_prompt_scene_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    scene: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text)
    variables: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft/active/archived
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

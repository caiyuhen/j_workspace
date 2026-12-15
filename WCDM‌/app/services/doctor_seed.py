"""医生账号初始化。

演示阶段不做密码登录，医生通过前端「身份切换」按钮选择身份（session 存 doctor_id）。
启动时幂等保证内置医生存在，便于权限校验与计划负责/授权关系建立。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.models import Doctor

# 内置医生（按 name 幂等）
_DEFAULT_DOCTORS = [
    {"name": "李医生", "title": "主治医师", "department": "胃肠外科"},
    {"name": "王医生", "title": "副主任医师", "department": "临床营养科"},
]


def ensure_seed_doctors(db: Session) -> int:
    """幂等创建内置医生，返回新增数量。"""
    added = 0
    for spec in _DEFAULT_DOCTORS:
        exists = db.query(Doctor).filter(Doctor.name == spec["name"]).one_or_none()
        if exists is None:
            db.add(Doctor(**spec, is_active=True))
            added += 1
    if added:
        db.commit()
    return added


def list_active_doctors(db: Session) -> list[Doctor]:
    return db.query(Doctor).filter(Doctor.is_active.is_(True)).order_by(Doctor.id.asc()).all()

"""
Web 层公共依赖：session 中的 p_id 绑定与患者解析。

需求 1：启动时 URL 携带 ?p_id=80005483，写入 session["p_id"]；
后续所有接口从 session 取 p_id，不允许请求体伪造他人身份。
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from app.db.models import Patient
from app.services import patient_service


def bind_p_id(request: Request, p_id: Optional[int] = None) -> Optional[int]:
    """入口页/接口携带 p_id 时写入 session；返回当前 session 的 p_id。"""
    if p_id is not None:
        request.session["p_id"] = int(p_id)
    return request.session.get("p_id")


def get_current_p_id(request: Request) -> int:
    p_id = request.session.get("p_id")
    if not p_id:
        raise HTTPException(status_code=400, detail="会话未绑定 p_id，请先通过 ?p_id= 进入系统")
    return int(p_id)


def get_current_patient(request: Request, db: Session) -> Patient:
    p_id = get_current_p_id(request)
    patient = patient_service.get_by_ooh_id(db, p_id)
    if patient is None:
        raise HTTPException(
            status_code=404,
            detail=f"患者 {p_id} 尚未初始化，请先运行 Agent 生成管理计划",
        )
    return patient

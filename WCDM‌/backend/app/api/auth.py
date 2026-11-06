"""登录（简单登录）：手机号 → 查找/创建患者 → 返回 JWT。"""
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.patient import Patient
from app.schemas.common import ok
from app.security import create_access_token
from app.services.disease_profile import (
    BASE_DIMENSIONS,
    disease_options,
    normalize_diseases,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    phone: str = Field(min_length=6, max_length=32)
    oohPatientId: int | None = None
    name: str | None = None
    # 建档时显式选择的疾病（档案 code 或中文名），可多选；为空则仅用基础维度集
    diseases: list[str] | None = None


def _derive_ooh_id(phone: str) -> int:
    digest = hashlib.md5(phone.encode("utf-8")).hexdigest()
    return int(digest[:9], 16) % 1_000_000_000 + 1_000_000_000


@router.get("/diseases")
def list_diseases() -> dict:
    """疾病目录：供两端登录页渲染选择项（无需鉴权）。"""
    return ok(
        {
            "baseDimensions": list(BASE_DIMENSIONS),
            "diseases": disease_options(),
        }
    )


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict:
    diseases = normalize_diseases(payload.diseases)
    patient = None
    patient_by_phone = db.execute(
        select(Patient).where(Patient.phone == payload.phone)
    ).scalar_one_or_none()
    patient_by_ooh = None
    if payload.oohPatientId is not None:
        patient_by_ooh = db.execute(
            select(Patient).where(Patient.ooh_patient_id == payload.oohPatientId)
        ).scalar_one_or_none()

    changed = False
    if patient_by_ooh is not None:
        patient = patient_by_ooh
        # 显式指定 OOH 患者 ID 时，以该映射为准，并把手机号绑定迁过去。
        if patient_by_phone is not None and patient_by_phone.id != patient.id:
            patient_by_phone.phone = None
            changed = True
        if patient.phone != payload.phone:
            patient.phone = payload.phone
            changed = True
    elif patient_by_phone is not None:
        patient = patient_by_phone
        if payload.oohPatientId is not None and patient.ooh_patient_id != payload.oohPatientId:
            patient.ooh_patient_id = payload.oohPatientId
            changed = True

    if patient is None:
        patient = Patient(
            phone=payload.phone,
            ooh_patient_id=payload.oohPatientId or _derive_ooh_id(payload.phone),
            name=payload.name,
            diseases=diseases or None,
        )
        db.add(patient)
        db.commit()
        db.refresh(patient)
    else:
        if payload.name and patient.name != payload.name:
            patient.name = payload.name
            changed = True
        if payload.diseases is not None and (patient.diseases or []) != diseases:
            patient.diseases = diseases or None
            changed = True
        if changed:
            db.commit()
            db.refresh(patient)
    token = create_access_token(patient.id)
    return ok(
        {
            "token": token,
            "patientId": patient.id,
            "oohPatientId": patient.ooh_patient_id,
            "name": patient.name,
            "diseases": patient.diseases or [],
        }
    )

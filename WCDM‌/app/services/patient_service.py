"""
患者服务：按 ooh_patient_id upsert 本地 patient 表。
身份字段只采信身份守卫提取的本人信息。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.db.models import Patient


def upsert_patient(
    db: Session,
    ooh_patient_id: int,
    identity: Dict[str, Any],
    structured: Optional[Dict[str, Any]] = None,
) -> Patient:
    patient = db.query(Patient).filter(
        Patient.ooh_patient_id == ooh_patient_id
    ).one_or_none()

    diseases = None
    if structured is not None and (
        "diagnoses" in structured or "highRiskDiseases" in structured
    ):
        diseases = []
        for key in ("diagnoses", "highRiskDiseases"):
            for item in structured.get(key) or []:
                if isinstance(item, dict) and item.get("disease"):
                    disease = item["disease"]
                    if disease not in diseases:
                        diseases.append(disease)

    if patient is None:
        patient = Patient(ooh_patient_id=ooh_patient_id)
        db.add(patient)

    patient.name = identity.get("NAME")
    patient.phone = identity.get("PHONE")
    if identity.get("SEX") is not None:
        # 性别等附加身份信息无独立列，并入 diseases 之外不强行扩列，保持表结构
        pass
    if diseases is not None:
        patient.diseases = diseases
    db.flush()
    return patient


def get_by_ooh_id(db: Session, ooh_patient_id: int) -> Optional[Patient]:
    return db.query(Patient).filter(
        Patient.ooh_patient_id == ooh_patient_id
    ).one_or_none()

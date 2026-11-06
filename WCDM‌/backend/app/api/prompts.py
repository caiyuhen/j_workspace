"""提示词管理：查询 / 优化增强（生成候选草稿）/ 激活。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.db import get_db
from app.deps import get_current_patient, get_llm
from app.models.patient import Patient
from app.prompts.defaults import DEFAULT_PROMPTS
from app.prompts.service import PromptService
from app.schemas.common import ok

router = APIRouter(prefix="/api/prompts", tags=["prompts"])


class OptimizeRequest(BaseModel):
    feedback: str


def _row_to_dict(row) -> dict:
    return {
        "id": row.id,
        "scene": row.scene,
        "name": row.name,
        "content": row.content,
        "version": row.version,
        "isActive": row.is_active,
        "status": row.status,
        "note": row.note,
    }


@router.get("")
def list_prompts(
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    service = PromptService(db)
    return ok(
        [
            {"scene": scene, "content": service.get_content(scene)}
            for scene in DEFAULT_PROMPTS
        ]
    )


@router.get("/{scene}")
def get_prompt(
    scene: str,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    service = PromptService(db)
    active = service.get_active(scene)
    return ok(
        {
            "scene": scene,
            "content": service.get_content(scene),
            "activeVersion": active.version if active else None,
        }
    )


@router.post("/{scene}/optimize")
def optimize_prompt(
    scene: str,
    payload: OptimizeRequest,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    row = PromptService(db, llm).optimize(scene, payload.feedback)
    return ok(_row_to_dict(row))


@router.post("/{prompt_id}/activate")
def activate_prompt(
    prompt_id: int,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
) -> dict:
    try:
        row = PromptService(db).activate(prompt_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ok(_row_to_dict(row))

"""附件上传（多模态）：落盘 + 调用大模型材料上传 + 记录元数据。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.db import get_db
from app.deps import get_current_patient, get_llm
from app.models.attachment import Attachment
from app.models.patient import Patient
from app.schemas.common import ok

router = APIRouter(prefix="/api/attachments", tags=["attachments"])

_UPLOAD_DIR = Path("var/uploads")


@router.post("/upload")
async def upload(
    file: UploadFile = File(...),
    conversationId: int | None = Form(default=None),
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    llm: LlmClient = Depends(get_llm),
) -> dict:
    content = await file.read()
    target_dir = _UPLOAD_DIR / str(patient.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / (file.filename or "upload.bin")
    dest.write_bytes(content)

    result = llm.upload_material(
        file.filename or "upload.bin", content, file.content_type or "application/octet-stream"
    )
    files = result.get("files") or []
    rag_ready = bool(files and files[0].get("rag_ready"))

    attachment = Attachment(
        patient_id=patient.id,
        conversation_id=conversationId,
        file_name=file.filename or "upload.bin",
        file_path=str(dest),
        file_size=len(content),
        content_type=file.content_type,
        kb_namespace="materials",
        rag_ready=rag_ready,
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)
    return ok(
        {
            "id": attachment.id,
            "fileName": attachment.file_name,
            "filePath": attachment.file_path,
            "ragReady": attachment.rag_ready,
            "ragMeta": result.get("rag_meta"),
        }
    )

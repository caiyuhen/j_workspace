"""Agent 对话入口（SSE 流式）：Harness + Loop + Hooks + Tools。"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.adapters.ooh.provider import PatientDataProvider
from app.agent.loop import build_loop
from app.db import get_db
from app.deps import get_current_patient, get_llm, get_provider
from app.models.conversation import Conversation, Message
from app.models.patient import Patient

router = APIRouter(prefix="/api/agent", tags=["agent"])


class ChatRequest(BaseModel):
    message: str
    conversationId: int | None = None


def _sse(event: dict) -> str:
    return f"event: {event['event']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _resolve_conversation(
    db: Session, patient_id: int, conversation_id: int | None, message: str
) -> Conversation:
    if conversation_id is not None:
        conversation = db.get(Conversation, conversation_id)
        if conversation is not None and conversation.patient_id == patient_id:
            return conversation
    conversation = Conversation(patient_id=patient_id, title=message[:30])
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


@router.post("/chat")
async def chat(
    payload: ChatRequest,
    patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db),
    provider: PatientDataProvider = Depends(get_provider),
    llm: LlmClient = Depends(get_llm),
) -> StreamingResponse:
    conversation = _resolve_conversation(
        db, patient.id, payload.conversationId, payload.message
    )
    conversation_id = conversation.id
    db.add(Message(conversation_id=conversation_id, role="user", content=payload.message))
    db.commit()

    loop = build_loop(db, provider, llm)

    async def event_stream():
        assistant_text = ""
        yield _sse({"event": "start", "data": {"conversationId": conversation_id}})
        async for event in loop.run(
            patient.id, conversation_id=conversation_id, user_message=payload.message
        ):
            if event["event"] == "token":
                assistant_text += event["data"].get("content", "")
            yield _sse(event)
        if assistant_text:
            db.add(
                Message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=assistant_text,
                )
            )
            db.commit()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

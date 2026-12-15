"""
Agent 编排服务：把 AgentEngine 产物落库并回推 OOH，是 Web 层调用的统一入口。

流程：
  engine.run（Hook+Loop）
    → patient_service.upsert_patient
    → plan_service.save_plan（主表+8 子表，内含 OOH save 回推）
    → task_service.save_tasks（每日任务结构化落库）
    → 写 message 记录本次 Agent 运行摘要
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from app.adapters.llm.client import LLMClient
from app.adapters.ooh.client import OOHClient
from app.agent.engine import AgentEngine, AgentRunResult
from app.agent.hooks.audit import AuditHook
from app.db.models import Conversation, Message
from app.services import patient_service, plan_service, scale_service, task_service

logger = logging.getLogger(__name__)


def run_full_pipeline(
    db: Session,
    ooh_patient_id: int,
    progress: Optional[Callable[[str, str, str], None]] = None,
    ooh: Optional[OOHClient] = None,
    llm: Optional[LLMClient] = None,
) -> Dict[str, Any]:
    ooh = ooh or OOHClient()
    llm = llm or LLMClient()

    # 先建审计 hook（trace_id 由引擎生成，这里用临时占位，引擎内部会自建审计）
    engine = AgentEngine(ooh=ooh, llm=llm)
    result: AgentRunResult = engine.run(ooh_patient_id, progress=progress)

    # 1) 患者 upsert（审计外键 audit_log.patient_id → patient.id，必须先落本地患者）
    patient = patient_service.upsert_patient(
        db, ooh_patient_id, result.identity, result.structured
    )
    db.commit()

    # 2) 用引擎 trace_id 补记编排过程，patient_id 必须是本地 patient 主键（OOH 患者号会触发外键冲突）
    audit = AuditHook(db, result.trace_id, patient_id=patient.id)
    for entry in result.loop_log:
        audit.record(action=entry["stage"] + ":" + entry["status"], detail=entry.get("detail", ""),
                     hook=entry["stage"])

    # 3) 计划落库 + OOH 回推
    plan = plan_service.save_plan(
        db, patient.id, ooh_patient_id, result.plan, result.trace_id, ooh=ooh
    )

    # 4) 每日任务落库
    tasks = task_service.save_tasks(db, plan, result.tasks)

    # 4.1) 量表任务绑定：按主任务维度适配，本地标准量表库优先，缺失则经 LLM 检索沉淀
    scale_bindings = scale_service.bind_scales_for_plan(db, plan, tasks, llm=llm)
    audit.record(
        action="scale_binding:done",
        detail=f"按维度建立 {len(scale_bindings)} 条量表必填关联",
        payload={"binding_ids": [b.id for b in scale_bindings]},
        hook="scale",
    )

    # 4) 会话与消息留痕
    convo = db.query(Conversation).filter(
        Conversation.patient_id == patient.id
    ).order_by(Conversation.id.desc()).first()
    if convo is None:
        convo = Conversation(patient_id=patient.id, title="全病程管理助手")
        db.add(convo)
        db.flush()

    summary = (
        f"已为患者 {result.identity.get('NAME')}（{ooh_patient_id}）生成"
        f"《{plan.title}》并拆解 {len(tasks)} 条每日任务。"
    )
    db.add(Message(
        conversation_id=convo.id, role="assistant", content=summary,
        tool_calls={"trace_id": result.trace_id, "stages": [e["stage"] for e in result.loop_log]},
        rag_meta={"rag": result.rag_meta},
    ))
    db.commit()

    return {
        "trace_id": result.trace_id,
        "patient_pk": patient.id,
        "plan_id": plan.id,
        "ooh_plan_id": plan.ooh_plan_id,
        "title": plan.title,
        "task_count": len(tasks),
        "scale_binding_count": len(scale_bindings),
        "structured_file": result.structured_file,
        "attachment_file": result.attachment_file,
        "plan_file": result.plan_file,
        "task_file": result.task_file,
        "loop_log": result.loop_log,
        "high_risk_diseases": result.structured.get("highRiskDiseases", []),
    }

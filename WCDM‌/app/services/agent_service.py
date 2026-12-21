"""
Agent 编排服务：把 AgentEngine 产物落库并回推 OOH，是 Web 层调用的统一入口。

流程：
  engine.run（Hook+Loop）
    → patient_service.upsert_patient
    → plan_service.save_plan（主表+8 子表，内含 OOH outbox/回推）
    → task_service.save_tasks（每日任务结构化落库）
    → 写 message 记录本次 Agent 运行摘要

AgentRun 固定 trace 与阶段事件；同一幂等键的成功结果直接重放，失败后复用
已落库的引擎产物继续重试，不承诺任意 LLM 调用本身可以断点续跑。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable, Dict, Optional

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.adapters.llm.client import LLMClient
from app.adapters.ooh.client import OOHClient
from app.agent.engine import AgentEngine, AgentRunResult
from app.agent.hooks.audit import AuditHook
from app.db.models import Conversation, Message, OOHMeasuredFact
from app.services import (
    agent_run_service,
    mongo_log_service as logs,
    patient_service,
    plan_service,
    scale_service,
    task_service,
)

logger = logging.getLogger(__name__)

_ENGINE_RESULT_FIELDS = (
    "trace_id", "patient_id", "identity", "structured", "plan", "tasks",
    "measured_baseline_codes", "loop_log", "rag_meta", "measured_facts",
    "fetch_status", "fetch_errors",
    "structured_file", "attachment_file", "plan_file", "task_file",
)


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _engine_result_payload(result: AgentRunResult) -> Dict[str, Any]:
    return _jsonable({name: getattr(result, name) for name in _ENGINE_RESULT_FIELDS})


def _persist_measured_facts(
    db: Session,
    *,
    patient_id: int,
    ooh_patient_id: int,
    trace_id: str,
    facts: list[Dict[str, Any]],
) -> None:
    rows: Dict[str, Dict[str, Any]] = {}
    for fact in facts:
        fact_key = fact.get("factKey")
        code = fact.get("code")
        if not fact_key or code is None or fact.get("value") is None:
            continue
        source_path = str(fact.get("sourcePath") or "")
        rows[fact_key] = {
            "patient_id": patient_id,
            "ooh_patient_id": ooh_patient_id,
            "trace_id": trace_id,
            "fact_key": fact_key,
            "source": source_path.split(".", 1)[0][:32] or "unknown",
            "source_path": source_path,
            "code": str(code),
            "norm_code": str(fact.get("normCode") or "")[:128],
            "value": _jsonable(fact.get("value")),
            "unit": str(fact["unit"]) if fact.get("unit") is not None else None,
            "measured_at": (
                str(fact["measuredAt"])
                if fact.get("measuredAt") is not None else None
            ),
        }
    if not rows:
        return
    stmt = pg_insert(OOHMeasuredFact).values(list(rows.values()))
    stmt = stmt.on_conflict_do_nothing(
        constraint="uq_ooh_measured_fact_trace_key"
    )
    db.execute(stmt)


def run_full_pipeline(
    db: Session,
    ooh_patient_id: int,
    progress: Optional[Callable[[str, str, str], None]] = None,
    ooh: Optional[OOHClient] = None,
    llm: Optional[LLMClient] = None,
    idempotency_key: Optional[str] = None,
    trace_id: Optional[str] = None,
    trigger: str = "MANUAL",
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    ooh = ooh or OOHClient()
    llm = llm or LLMClient()
    run = agent_run_service.begin_run(
        db,
        ooh_patient_id,
        idempotency_key=idempotency_key,
        trace_id=trace_id,
        trigger=trigger,
    )
    if run.status == "SUCCESS" and run.result is not None:
        return {**run.result, "idempotent_replay": True}

    run_id = run.id
    run_started = time.perf_counter()
    audit = AuditHook(
        db,
        run.trace_id,
        patient_id=run.patient_id,
        run_id=run_id,
        plan_id=run.plan_id,
        ooh_patient_id=ooh_patient_id,
    )
    try:
        if run.engine_result:
            engine_payload = dict(run.engine_result)
            engine_payload.setdefault("patient_id", ooh_patient_id)
            engine_payload.setdefault("measured_baseline_codes", [])
            engine_payload.setdefault("measured_facts", [])
            engine_payload.setdefault("fetch_status", {})
            engine_payload.setdefault("fetch_errors", {})
            result = AgentRunResult(**engine_payload)
        else:
            with agent_run_service.tracked_stage(db, run, "engine"):
                engine = AgentEngine(ooh=ooh, llm=llm, audit_hook=audit)
                result = engine.run(
                    ooh_patient_id, progress=progress, trace_id=run.trace_id
                )
            result.trace_id = run.trace_id
            # 在任何业务落库前持久化引擎产物，后续失败重试无需再次调用 LLM。
            run.engine_result = _engine_result_payload(result)
            db.commit()

        result.trace_id = run.trace_id

        with agent_run_service.tracked_stage(db, run, "patient"):
            patient = patient_service.upsert_patient(
                db, ooh_patient_id, result.identity, result.structured
            )
            _persist_measured_facts(
                db,
                patient_id=patient.id,
                ooh_patient_id=ooh_patient_id,
                trace_id=result.trace_id,
                facts=result.measured_facts,
            )
            db.commit()
            run.patient_id = patient.id
            audit.patient_id = patient.id

        with agent_run_service.tracked_stage(db, run, "plan"):
            plan = plan_service.save_plan(
                db, patient.id, ooh_patient_id, result.plan,
                result.trace_id, ooh=ooh, task_id=task_id,
            )
            run.plan_id = plan.id
            audit.plan_id = plan.id
            logs.link_run_to_plan(run_id, plan.id)

        with agent_run_service.tracked_stage(db, run, "tasks"):
            tasks = task_service.save_tasks(db, plan, result.tasks)

        with agent_run_service.tracked_stage(db, run, "scales"):
            scale_bindings = scale_service.bind_scales_for_plan(
                db, plan, tasks, llm=llm
            )
            audit.record(
                action="scale_binding:done",
                detail=f"按维度建立 {len(scale_bindings)} 条量表必填关联",
                payload={"binding_ids": [b.id for b in scale_bindings]},
                hook="scale",
            )

        with agent_run_service.tracked_stage(db, run, "message"):
            message_exists = db.query(Message.id).filter(
                Message.tool_calls["trace_id"].astext == result.trace_id
            ).first()
            if message_exists is None:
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
                    tool_calls={
                        "trace_id": result.trace_id,
                        "stages": [e["stage"] for e in result.loop_log],
                    },
                    rag_meta={"rag": result.rag_meta},
                ))
                db.commit()

        response = {
            "run_id": run_id,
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
        agent_run_service.succeed_run(db, run, response)
        return response
    except Exception as exc:
        stage = getattr(run, "stage", None) or "pipeline"
        try:
            db.rollback()
            current = db.get(agent_run_service.AgentRun, run_id)
            if current is not None and current.status != "FAILED":
                agent_run_service.fail_run(
                    db, current, stage, exc,
                    (time.perf_counter() - run_started) * 1000,
                )
        except Exception:
            logger.exception("AgentRun 失败状态落库异常 run_id=%s", run_id)
        raise

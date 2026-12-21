"""Agent 运行记录与阶段耗时；同一业务幂等键支持成功结果重放和失败重试。"""
from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AgentRun
from app.services import mongo_log_service as logs
from app.services.ooh_outbox_service import safe_error


class AgentRunAlreadyRunning(RuntimeError):
    """同一患者的幂等键已有正在执行的生成任务。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _resume_existing_run(db: Session, run: AgentRun) -> AgentRun:
    if run.status == "SUCCESS" and run.result is not None:
        return run
    if run.status == "RUNNING":
        raise AgentRunAlreadyRunning(f"生成任务正在执行: {run.trace_id}")

    # 条件更新把 FAILED -> RUNNING 作为原子抢占；并发重试只有一个能成功。
    updated = db.query(AgentRun).filter(
        AgentRun.id == run.id,
        AgentRun.status == "FAILED",
    ).update(
        {
            AgentRun.status: "RUNNING",
            AgentRun.stage: None,
            AgentRun.error_code: None,
            AgentRun.error_message: None,
            AgentRun.finished_at: None,
            AgentRun.started_at: _now(),
            AgentRun.attempt: AgentRun.attempt + 1,
        },
        synchronize_session=False,
    )
    db.commit()
    if updated != 1:
        db.rollback()
        current = db.get(AgentRun, run.id)
        if current is not None and current.status == "SUCCESS" and current.result is not None:
            return current
        trace_id = current.trace_id if current is not None else run.trace_id
        raise AgentRunAlreadyRunning(f"生成任务正在执行: {trace_id}")
    db.refresh(run)
    _emit_event(run, "run", "RETRY", detail=f"attempt={run.attempt}")
    return run


def begin_run(
    db: Session,
    ooh_patient_id: int,
    *,
    idempotency_key: Optional[str] = None,
    trace_id: Optional[str] = None,
    trigger: str = "MANUAL",
) -> AgentRun:
    key = (idempotency_key or "").strip() or None
    run = None
    if key:
        run = (
            db.query(AgentRun)
            .filter(
                AgentRun.ooh_patient_id == ooh_patient_id,
                AgentRun.idempotency_key == key,
            )
            .one_or_none()
        )
    if run is not None:
        return _resume_existing_run(db, run)

    run = AgentRun(
        trace_id=(trace_id or f"wcdm-{uuid.uuid4().hex[:24]}")[:64],
        idempotency_key=key,
        ooh_patient_id=ooh_patient_id,
        trigger=trigger,
        status="RUNNING",
        attempt=1,
    )
    db.add(run)
    try:
        db.commit()
        _emit_event(run, "run", "STARTED", detail=f"trigger={trigger}")
        return run
    except IntegrityError:
        # 两个请求可能同时通过“先查后插”；唯一索引只允许一个 idempotency key。
        db.rollback()
        if not key:
            raise
        run = db.query(AgentRun).filter(
            AgentRun.ooh_patient_id == ooh_patient_id,
            AgentRun.idempotency_key == key,
        ).one_or_none()
        if run is None:
            raise
        return _resume_existing_run(db, run)


def _emit_event(
    run: AgentRun,
    stage: str,
    status: str,
    *,
    duration_ms: Optional[float] = None,
    detail: str = "",
) -> None:
    logs.record_agent_event(
        run_id=run.id,
        stage=stage,
        status=status,
        attempt=run.attempt,
        duration_ms=duration_ms,
        detail=detail,
        trace_id=run.trace_id,
        patient_id=run.patient_id,
        plan_id=run.plan_id,
        context={
            "trigger": run.trigger,
            "ooh_patient_id": run.ooh_patient_id,
            "error_code": run.error_code,
        },
    )


def record_event(
    db: Session,
    run: AgentRun,
    stage: str,
    status: str,
    duration_ms: Optional[float] = None,
    detail: str = "",
) -> None:
    run.stage = stage
    db.commit()
    _emit_event(run, stage, status, duration_ms=duration_ms, detail=detail)


def fail_run(db: Session, run: AgentRun, stage: str, exc: Exception, duration_ms: float) -> None:
    run.status = "FAILED"
    run.stage = stage
    run.error_code = type(exc).__name__
    run.error_message = safe_error(exc)
    run.finished_at = _now()
    db.commit()
    _emit_event(
        run, stage, "FAILED",
        duration_ms=duration_ms,
        detail=safe_error(exc),
    )


def succeed_run(db: Session, run: AgentRun, result: Dict[str, Any]) -> None:
    run.status = "SUCCESS"
    run.result = result
    run.error_code = None
    run.error_message = None
    run.finished_at = _now()
    db.commit()
    _emit_event(
        run,
        "pipeline",
        "SUCCESS",
        detail=f"plan_id={result.get('plan_id')} tasks={result.get('task_count')}",
    )


@contextmanager
def tracked_stage(db: Session, run: AgentRun, stage: str) -> Iterator[None]:
    started = time.perf_counter()
    run.stage = stage
    db.commit()
    _emit_event(run, stage, "STARTED")
    try:
        yield
    except Exception as exc:
        fail_run(db, run, stage, exc, (time.perf_counter() - started) * 1000)
        raise
    else:
        record_event(
            db, run, stage, "SUCCESS",
            duration_ms=(time.perf_counter() - started) * 1000,
        )

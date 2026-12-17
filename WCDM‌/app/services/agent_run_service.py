"""Agent 运行记录与阶段耗时；同一业务幂等键支持成功结果重放和失败重试。"""
from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AgentRun, AgentRunEvent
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


def record_event(
    db: Session,
    run: AgentRun,
    stage: str,
    status: str,
    duration_ms: Optional[float] = None,
    detail: str = "",
) -> None:
    db.add(AgentRunEvent(
        run_id=run.id,
        stage=stage,
        attempt=run.attempt,
        status=status,
        duration_ms=round(duration_ms, 3) if duration_ms is not None else None,
        detail=(detail or "")[:2000] or None,
    ))
    run.stage = stage
    db.commit()


def fail_run(db: Session, run: AgentRun, stage: str, exc: Exception, duration_ms: float) -> None:
    run.status = "FAILED"
    run.stage = stage
    run.error_code = type(exc).__name__
    run.error_message = safe_error(exc)
    run.finished_at = _now()
    db.add(AgentRunEvent(
        run_id=run.id,
        stage=stage,
        attempt=run.attempt,
        status="FAILED",
        duration_ms=round(duration_ms, 3),
        detail=safe_error(exc),
    ))
    db.commit()


def succeed_run(db: Session, run: AgentRun, result: Dict[str, Any]) -> None:
    run.status = "SUCCESS"
    run.result = result
    run.error_code = None
    run.error_message = None
    run.finished_at = _now()
    db.commit()


@contextmanager
def tracked_stage(db: Session, run: AgentRun, stage: str) -> Iterator[None]:
    started = time.perf_counter()
    run.stage = stage
    db.commit()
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

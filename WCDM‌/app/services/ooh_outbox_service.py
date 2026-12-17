"""OOH 计划投递 outbox：本地事务留痕、指数退避重试与多 worker 行锁。"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.db.models import HealthPlan, OohOutboxEvent

logger = logging.getLogger(__name__)

_BASE_BACKOFF_SECONDS = 30
_MAX_BACKOFF_SECONDS = 3600


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def safe_error(exc: Exception) -> str:
    """仅保留异常类型，避免上游响应正文把患者信息写入运行日志。"""
    return type(exc).__name__


def mark_success(event: OohOutboxEvent, reference: Optional[str]) -> None:
    event.attempts = (event.attempts or 0) + 1
    event.status = "SUCCESS"
    event.ooh_reference = str(reference)[:128] if reference is not None else None
    event.sent_at = utcnow()
    event.next_attempt_at = None
    event.last_error = None


def mark_failure(event: OohOutboxEvent, exc: Exception) -> None:
    event.attempts = (event.attempts or 0) + 1
    event.last_error = safe_error(exc)
    if event.attempts >= (event.max_attempts or 8):
        event.status = "DEAD"
        event.next_attempt_at = None
        return
    delay = min(
        _MAX_BACKOFF_SECONDS,
        _BASE_BACKOFF_SECONDS * (2 ** max(event.attempts - 1, 0)),
    )
    event.status = "PENDING"
    event.next_attempt_at = utcnow() + timedelta(seconds=delay)


def retry_pending_outbox(
    db: Session,
    *,
    ooh: Any = None,
    limit: int = 50,
    force: bool = False,
) -> Dict[str, int]:
    """重试到期事件；force 用于人工立即重试，单条失败不阻断后续事件。"""
    if ooh is None:
        from app.adapters.ooh.client import OOHClient

        ooh = OOHClient()

    now = utcnow()
    query = db.query(OohOutboxEvent).filter(
        OohOutboxEvent.status == "PENDING",
        OohOutboxEvent.attempts < OohOutboxEvent.max_attempts,
    )
    if not force:
        query = query.filter(
            (OohOutboxEvent.next_attempt_at.is_(None))
            | (OohOutboxEvent.next_attempt_at <= now)
        )
    events = (
        query.order_by(OohOutboxEvent.id)
        .with_for_update(skip_locked=True)
        .limit(max(1, min(int(limit or 50), 500)))
        .all()
    )
    summary = {"scanned": len(events), "success": 0, "failed": 0, "dead": 0}

    # plan_service 反向依赖本模块，延迟导入避免循环引用。
    from app.services.plan_service import normalize_plan_content

    for event in events:
        try:
            if (
                event.operation in {"PLAN_SAVE", "PLAN_UPDATE"}
                and isinstance(event.payload, dict)
                and normalize_plan_content(event.payload)
            ):
                # JSON 字段内部变更不会被 SQLAlchemy 自动追踪。
                flag_modified(event, "payload")

            reference = ooh.save_plan(event.ooh_patient_id, event.payload)
            mark_success(event, reference)
            plan = db.query(HealthPlan).filter(HealthPlan.id == event.plan_id).one_or_none()
            if plan is not None:
                if reference is not None:
                    plan.ooh_plan_id = reference
                log = dict(plan.validation_log or {})
                log["ooh_push"] = "success"
                log["ooh_outbox_event_id"] = event.id
                plan.validation_log = log
            summary["success"] += 1
        except Exception as exc:
            mark_failure(event, exc)
            summary["failed"] += 1
            if event.status == "DEAD":
                summary["dead"] += 1
            logger.warning(
                "OOH outbox 投递失败 event=%s attempts=%s error=%s",
                event.id, event.attempts, safe_error(exc),
            )
        db.commit()

    return summary

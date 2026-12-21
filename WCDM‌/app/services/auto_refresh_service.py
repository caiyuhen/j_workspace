"""
健康计划自动刷新服务。

设计目标（定时 + 懒补结合，静默自动生成）：
- 过期检测：最新计划已无覆盖今天的任务，即视为需要刷新；从未生成过计划的患者不在此列
  （首次初始化仍由用户显式触发，避免为测试/空患者空跑 LLM）。
- 幂等：进程内标记 + PostgreSQL advisory lock 按 ooh_patient_id 互斥，定时任务与看板懒补、
  手动按钮并发时同一患者只会有一个生成在跑；非 PG 环境退回进程内锁。
- 失败退避：生成异常后在冷却期内跳过自动触发，force=True 可绕过冷却但不能绕过运行锁。
- 统一入口：手动 / 定时 / 懒补都走 ensure_refresh，底层复用 agent_service.run_full_pipeline。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db.connection import SessionLocal
from app.db.models import AgentRun, HealthPlan, Patient, Task
from app.services import agent_service
from app.services import mongo_log_service as logs
from app.services import task_service

logger = logging.getLogger(__name__)

# 正在生成中的患者（ooh_patient_id 集合），进程内幂等锁
_running_lock = threading.Lock()
_running_patients: Set[int] = set()
# 最近一次生成失败后的冷却截止时间（time.monotonic 秒）
_failure_cooldown_until: Dict[int, float] = {}


def ooh_configured() -> bool:
    """OOH 接入凭证是否齐备。

    pipeline 入口即需 OOHClient 拉取患者数据、落库后还要回推计划，base_url /
    app_id / PKCS#8 私钥任一缺失都无法运行，故三者同时非空才算配置完成。
    """
    cfg = settings.ooh
    return bool(cfg.base_url and cfg.app_id and cfg.private_key_base64)


def plan_needs_refresh(db: Session, patient_pk: int) -> bool:
    """判断患者当前是否需要刷新计划。

    规则：
    - 无任何计划 → False（首次初始化交用户显式触发，不自动空跑）。
    - 有计划但最新计划中、非跳过任务没有任何一条覆盖今天 → True（周期已结束/今日无在期任务）。
    """
    latest_plan = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient_pk)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    if latest_plan is None:
        return False

    today_iso = date.today().isoformat()
    tasks = (
        db.query(Task)
        .filter(Task.plan_id == latest_plan.id, Task.status != "SKIPPED")
        .all()
    )
    return not any(
        task_service._period_covers_date(t.period_key, today_iso) for t in tasks
    )


def is_refresh_running(ooh_patient_id: int) -> bool:
    with _running_lock:
        return ooh_patient_id in _running_patients


def _release_pg_advisory_lock(connection: Any, ooh_patient_id: int) -> None:
    """显式释放 session 级 advisory lock；清理失败时丢弃连接，避免锁残留。"""
    if connection is None:
        return
    try:
        connection.execute(
            text("SELECT pg_advisory_unlock(:patient_id)"),
            {"patient_id": ooh_patient_id},
        )
        connection.commit()
    except Exception:
        logger.exception("[auto-refresh] 释放患者 %s 的 PG advisory lock 失败", ooh_patient_id)
        try:
            # 物理连接失效后，PostgreSQL 会自动释放其上的 session 级锁
            connection.invalidate()
        except Exception:
            pass
    finally:
        try:
            connection.close()
        except Exception:
            logger.exception("[auto-refresh] 关闭患者 %s 的锁连接失败", ooh_patient_id)


def _db_failure_retry_after(db: Session, ooh_patient_id: int) -> int:
    """从最近一次终态 AgentRun 恢复失败冷却，使多进程/重启后仍生效。"""
    cooldown_seconds = settings.agent.refresh_failure_cooldown_seconds
    if cooldown_seconds <= 0 or not isinstance(db, Session):
        return 0
    latest = (
        db.query(AgentRun.status, AgentRun.finished_at)
        .filter(
            AgentRun.ooh_patient_id == ooh_patient_id,
            AgentRun.status.in_(["SUCCESS", "FAILED"]),
            AgentRun.finished_at.is_not(None),
        )
        .order_by(AgentRun.finished_at.desc(), AgentRun.id.desc())
        .first()
    )
    if latest is None or latest[0] != "FAILED" or latest[1] is None:
        return 0
    finished_at = latest[1]
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=timezone.utc)
    elapsed = (datetime.now(timezone.utc) - finished_at).total_seconds()
    remaining = cooldown_seconds - elapsed
    if remaining <= 0:
        return 0
    return min(cooldown_seconds, max(1, int(remaining + 0.999)))


def _record_refresh_skip(
    ooh_patient_id: int,
    trigger: str,
    reason: str,
    retry_after_seconds: Optional[int] = None,
    db: Optional[Session] = None,
) -> None:
    """尽力写入不含外部患者标识或错误详情的跳过审计，绝不影响刷新返回。"""
    owns_session = db is None
    try:
        if db is None:
            db = SessionLocal()

        # 兼容仅实现 close 的测试替身；没有完整会话能力时不产生异常噪声。
        if (
            not all(callable(getattr(db, name, None)) for name in ("query", "commit"))
            or not isinstance(getattr(db, "info", None), dict)
        ):
            return

        patient_pk: Optional[int] = None
        try:
            patient_pk = (
                db.query(Patient.id)
                .filter(Patient.ooh_patient_id == ooh_patient_id)
                .scalar()
            )
        except Exception:
            # 无法解析内部 PK 时保留 NULL；ooh_patient_id 绝不写入审计内容。
            patient_pk = None

        payload: Dict[str, Any] = {
            "trigger": (trigger or "MANUAL").strip().upper(),
            "reason": reason,
        }
        if retry_after_seconds is not None:
            payload["retry_after_seconds"] = retry_after_seconds

        logs.record_audit_after_commit(
            db,
            trace_id=None,
            patient_id=patient_pk,
            hook="auto_refresh",
            action="REFRESH_SKIPPED",
            payload=payload,
            detail=None,
        )
        db.commit()
    except Exception:
        try:
            if db is not None:
                db.rollback()
        except Exception:
            pass
        logger.warning("[auto-refresh] skipped 审计写入失败（reason=%s）", reason)
    finally:
        if owns_session and db is not None:
            try:
                db.close()
            except Exception:
                pass


def ensure_refresh(
    ooh_patient_id: int,
    progress: Optional[Callable[[str, str, str], None]] = None,
    force: bool = False,
    trigger: str = "MANUAL",
    idempotency_key: Optional[str] = None,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """幂等地为患者刷新计划。已在生成中则直接返回 skipped，不重复触发 LLM 流水线。

    force=True 仅忽略失败冷却，不会绕过正在生成中的锁。
    """
    # OOH 凭证缺失时直接短路，避免 OOHClient 对空私钥做 DER 解码抛出底层异常
    if not ooh_configured():
        logger.info("[auto-refresh] OOH 凭证未配置（base_url/app_id/私钥），跳过患者 %s 的刷新", ooh_patient_id)
        outcome = {"status": "skipped", "reason": "ooh_not_configured"}
        _record_refresh_skip(ooh_patient_id, trigger, outcome["reason"])
        return outcome

    skip_outcome: Optional[Dict[str, Any]] = None
    with _running_lock:
        if ooh_patient_id in _running_patients:
            logger.info("[auto-refresh] 患者 %s 已有生成任务在跑，跳过重复触发", ooh_patient_id)
            skip_outcome = {"status": "skipped", "reason": "already_running"}

        if skip_outcome is None and not force:
            now = time.monotonic()
            cooldown_until = _failure_cooldown_until.get(ooh_patient_id)
            if cooldown_until is not None:
                if cooldown_until > now:
                    retry_after = max(1, int(cooldown_until - now))
                    logger.info(
                        "[auto-refresh] 患者 %s 最近生成失败，冷却期内跳过，约 %s 秒后重试",
                        ooh_patient_id, retry_after,
                    )
                    skip_outcome = {
                        "status": "skipped",
                        "reason": "failure_cooldown",
                        "retry_after_seconds": retry_after,
                    }
                else:
                    _failure_cooldown_until.pop(ooh_patient_id, None)

        if skip_outcome is None:
            _running_patients.add(ooh_patient_id)

    if skip_outcome is not None:
        _record_refresh_skip(
            ooh_patient_id,
            trigger,
            skip_outcome["reason"],
            skip_outcome.get("retry_after_seconds"),
        )
        return skip_outcome

    # 后台线程使用独立会话；调用方（API 线程）的会话会随响应关闭
    db: Optional[Session] = None
    lock_connection: Any = None
    try:
        db = SessionLocal()

        # 使用独立连接持有 session 级 advisory lock，避免 pipeline commit 后
        # 会话连接归还连接池而导致锁提前释放或落到其他请求复用的连接上。
        get_bind = getattr(db, "get_bind", None)
        if get_bind is not None:
            bind = get_bind()
            if getattr(getattr(bind, "dialect", None), "name", None) == "postgresql":
                lock_connection = bind.engine.connect()
                acquired = lock_connection.execute(
                    text("SELECT pg_try_advisory_lock(:patient_id)"),
                    {"patient_id": ooh_patient_id},
                ).scalar()
                # 提交 SELECT 所在事务；session 级锁在 commit 后仍由该连接持有
                lock_connection.commit()
                if not acquired:
                    logger.info(
                        "[auto-refresh] 患者 %s 已被其他进程生成，跳过重复触发",
                        ooh_patient_id,
                    )
                    outcome = {"status": "skipped", "reason": "already_running"}
                    _record_refresh_skip(
                        ooh_patient_id, trigger, outcome["reason"], db=db
                    )
                    return outcome

        if not force:
            retry_after = _db_failure_retry_after(db, ooh_patient_id)
            if retry_after > 0:
                logger.info(
                    "[auto-refresh] 患者 %s 最近 AgentRun 失败，跨进程冷却中，约 %s 秒后重试",
                    ooh_patient_id, retry_after,
                )
                outcome = {
                    "status": "skipped",
                    "reason": "failure_cooldown",
                    "retry_after_seconds": retry_after,
                }
                _record_refresh_skip(
                    ooh_patient_id,
                    trigger,
                    outcome["reason"],
                    retry_after_seconds=retry_after,
                    db=db,
                )
                return outcome

        try:
            pipeline_kwargs: Dict[str, Any] = {}
            if task_id is not None:
                pipeline_kwargs["task_id"] = task_id
            if idempotency_key:
                result = agent_service.run_full_pipeline(
                    db, ooh_patient_id, progress=progress, trigger=trigger,
                    idempotency_key=idempotency_key, **pipeline_kwargs,
                )
            else:
                result = agent_service.run_full_pipeline(
                    db, ooh_patient_id, progress=progress, trigger=trigger,
                    **pipeline_kwargs,
                )
        except Exception:
            cooldown_seconds = settings.agent.refresh_failure_cooldown_seconds
            if cooldown_seconds > 0:
                with _running_lock:
                    _failure_cooldown_until[ooh_patient_id] = (
                        time.monotonic() + cooldown_seconds
                    )
            raise

        with _running_lock:
            _failure_cooldown_until.pop(ooh_patient_id, None)
        logger.info("[auto-refresh] 患者 %s 计划刷新完成 plan_id=%s",
                    ooh_patient_id, result.get("plan_id"))
        return {"status": "done", "result": result}
    finally:
        try:
            _release_pg_advisory_lock(lock_connection, ooh_patient_id)
        finally:
            try:
                if db is not None:
                    db.close()
            except Exception:
                # 清理异常不应覆盖 pipeline 的原始异常；连接关闭也会由连接池兜底
                logger.exception("[auto-refresh] 关闭患者 %s 的刷新会话失败", ooh_patient_id)
            finally:
                with _running_lock:
                    _running_patients.discard(ooh_patient_id)


def list_patients_needing_refresh(db: Session) -> List[Patient]:
    """扫描全部在库患者，返回最新计划已过期、需要自动刷新的患者。"""
    patients = db.query(Patient).order_by(Patient.id.asc()).all()
    return [p for p in patients if plan_needs_refresh(db, p.id)]


def run_scheduled_refresh() -> Dict[str, int]:
    """定时任务入口：扫描并静默刷新所有过期患者，返回处理计数。"""
    # 凭证未配置时整个定时任务直接跳过，避免对所有过期患者反复空跑、刷错误日志
    if not ooh_configured():
        logger.info("[auto-refresh] OOH 凭证未配置，本次定时刷新整体跳过")
        return {"candidates": 0, "done": 0, "skipped": 0, "failed": 0}

    db = SessionLocal()
    try:
        targets = list_patients_needing_refresh(db)
        ooh_ids = [p.ooh_patient_id for p in targets]
        latest_plan_ids: Dict[int, int] = {}
        for patient in targets:
            plan_id = (
                db.query(HealthPlan.id)
                .filter(HealthPlan.patient_id == patient.id)
                .order_by(HealthPlan.created_at.desc(), HealthPlan.id.desc())
                .limit(1)
                .scalar()
            )
            if plan_id is not None:
                latest_plan_ids[patient.ooh_patient_id] = plan_id
    finally:
        db.close()

    done = skipped = failed = 0
    for ooh_id in ooh_ids:
        try:
            plan_id = latest_plan_ids.get(ooh_id)
            idempotency_key = (
                f"scheduled:{ooh_id}:plan:{plan_id}" if plan_id is not None else None
            )
            outcome = ensure_refresh(
                ooh_id, trigger="SCHEDULED", idempotency_key=idempotency_key
            )
            if outcome["status"] == "skipped":
                skipped += 1
            else:
                done += 1
        except Exception:
            failed += 1
            logger.exception("[auto-refresh] 定时刷新患者 %s 失败", ooh_id)

    logger.info(
        "[auto-refresh] 定时扫描完成：候选 %s，成功 %s，跳过 %s，失败 %s",
        len(ooh_ids), done, skipped, failed,
    )
    return {"candidates": len(ooh_ids), "done": done, "skipped": skipped, "failed": failed}

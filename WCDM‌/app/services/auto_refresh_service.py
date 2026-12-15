"""
健康计划自动刷新服务。

设计目标（定时 + 懒补结合，静默自动生成）：
- 过期检测：最新计划已无覆盖今天的任务，即视为需要刷新；从未生成过计划的患者不在此列
  （首次初始化仍由用户显式触发，避免为测试/空患者空跑 LLM）。
- 幂等：进程内按 ooh_patient_id 加锁，定时任务与看板懒补、手动按钮并发时同一患者只会有一个生成在跑。
- 统一入口：手动 / 定时 / 懒补都走 ensure_refresh，底层复用 agent_service.run_full_pipeline。

注意：锁是单进程内存锁，与当前单 worker uvicorn 部署匹配；多 worker 部署需改为数据库/advisory lock。
"""
from __future__ import annotations

import logging
import threading
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from app.config import settings
from app.db.connection import SessionLocal
from app.db.models import HealthPlan, Patient, Task
from app.services import agent_service, task_service

logger = logging.getLogger(__name__)

# 正在生成中的患者（ooh_patient_id 集合），进程内幂等锁
_running_lock = threading.Lock()
_running_patients: Set[int] = set()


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


def ensure_refresh(
    ooh_patient_id: int,
    progress: Optional[Callable[[str, str, str], None]] = None,
) -> Dict[str, Any]:
    """幂等地为患者刷新计划。已在生成中则直接返回 skipped，不重复触发 LLM 流水线。"""
    # OOH 凭证缺失时直接短路，避免 OOHClient 对空私钥做 DER 解码抛出底层异常
    if not ooh_configured():
        logger.info("[auto-refresh] OOH 凭证未配置（base_url/app_id/私钥），跳过患者 %s 的刷新", ooh_patient_id)
        return {"status": "skipped", "reason": "ooh_not_configured"}

    with _running_lock:
        if ooh_patient_id in _running_patients:
            logger.info("[auto-refresh] 患者 %s 已有生成任务在跑，跳过重复触发", ooh_patient_id)
            return {"status": "skipped", "reason": "already_running"}
        _running_patients.add(ooh_patient_id)

    # 后台线程使用独立会话；调用方（API 线程）的会话会随响应关闭
    db = SessionLocal()
    try:
        result = agent_service.run_full_pipeline(db, ooh_patient_id, progress=progress)
        logger.info("[auto-refresh] 患者 %s 计划刷新完成 plan_id=%s",
                    ooh_patient_id, result.get("plan_id"))
        return {"status": "done", "result": result}
    finally:
        db.close()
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
    finally:
        db.close()

    done = skipped = failed = 0
    for ooh_id in ooh_ids:
        try:
            outcome = ensure_refresh(ooh_id)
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

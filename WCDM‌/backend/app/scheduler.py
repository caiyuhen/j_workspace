"""定时任务：每日任务维护（到期/全完成→重生成）+ 每周评估汇总。

惰性触发（对话/查询时）已在领域服务中实现；此处为兜底定时触发。
"""
from __future__ import annotations

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from app.adapters.llm.client import build_llm_client
from app.adapters.ooh.provider import build_provider
from app.config import get_settings
from app.db import SessionLocal
from app.models.patient import Patient
from app.services.assess_service import AssessService
from app.services.plan_service import PlanService
from app.services.task_service import TaskService


def _patients_with_active_plan(db) -> list[Patient]:
    """仅已确认（生效）计划的患者才参与任务维护与评估。"""
    plan_service = PlanService(db, None)
    patients = db.execute(select(Patient)).scalars().all()
    return [p for p in patients if plan_service.get_active_plan(p.id) is not None]


def daily_task_maintenance() -> int:
    """遍历生效计划患者：过期任务标记 + 需重生成则重新生成。返回处理任务数。"""
    settings = get_settings()
    db = SessionLocal()
    try:
        llm = build_llm_client(settings)
        task_service = TaskService(db, llm)
        plan_service = PlanService(db, llm)
        affected = 0
        for patient in _patients_with_active_plan(db):
            task_service.expire_overdue(patient.id)
            plan = plan_service.get_active_plan(patient.id)
            if plan is None:
                continue
            if task_service.need_regenerate(patient.id, plan.id):
                created = task_service.generate(patient.id, plan)
                affected += len(created)
        return affected
    finally:
        db.close()


def weekly_assessment() -> int:
    """遍历生效计划患者执行周度评估。返回评估数。"""
    db = SessionLocal()
    try:
        assess_service = AssessService(db)
        plan_service = PlanService(db, None)
        count = 0
        for patient in _patients_with_active_plan(db):
            plan = plan_service.get_active_plan(patient.id)
            if plan is None:
                continue
            assess_service.evaluate(patient.id, plan.id, period="weekly")
            count += 1
        return count
    finally:
        db.close()


def build_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    scheduler.add_job(daily_task_maintenance, "cron", hour=2, minute=0, id="daily_tasks")
    scheduler.add_job(weekly_assessment, "cron", day_of_week="mon", hour=3, minute=0,
                      id="weekly_assessment")
    return scheduler

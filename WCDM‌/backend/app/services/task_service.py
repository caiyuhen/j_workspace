"""任务生成/查询/完成服务。

任务本地为唯一源：依当前计划经 LLM 生成结构化任务，入库 task 表；
完成记录写入 task_completion，供七维评估汇总。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient
from app.models.plan import HealthPlan
from app.models.task import Task, TaskCompletion

TASK_BATCH_DAYS = 7  # 一个任务批次的有效窗口（天）
_TERMINAL = ("DONE", "EXPIRED")


class TaskService:
    def __init__(self, db: Session, llm: LlmClient):
        self.db = db
        self.llm = llm

    # ---------- 查询 ----------
    def list_by_plan(self, patient_id: int, plan_id: int | None = None) -> list[Task]:
        stmt = select(Task).where(Task.patient_id == patient_id)
        if plan_id is not None:
            stmt = stmt.where(Task.plan_id == plan_id)
        stmt = stmt.order_by(Task.id.asc())
        return list(self.db.execute(stmt).scalars().all())

    def get_active(self, patient_id: int, plan_id: int | None = None) -> list[Task]:
        """当前待完成任务。"""
        stmt = select(Task).where(
            Task.patient_id == patient_id, Task.status == "PENDING"
        )
        if plan_id is not None:
            stmt = stmt.where(Task.plan_id == plan_id)
        stmt = stmt.order_by(Task.id.asc())
        return list(self.db.execute(stmt).scalars().all())

    def need_regenerate(self, patient_id: int, plan_id: int, now: datetime | None = None) -> bool:
        """无任务 / 全部完成或过期 / 存在已过期任务 → 需（重新）生成。"""
        now = now or datetime.now(timezone.utc)
        tasks = self.list_by_plan(patient_id, plan_id)
        if not tasks:
            return True
        if all(t.status in _TERMINAL for t in tasks):
            return True
        for t in tasks:
            if t.status == "EXPIRED":
                return True
            if t.status == "PENDING" and t.due_at is not None:
                due = t.due_at
                if due.tzinfo is None:
                    due = due.replace(tzinfo=timezone.utc)
                if due < now:
                    return True
        return False

    # ---------- 生成 ----------
    def generate(self, patient_id: int, plan: HealthPlan) -> list[Task]:
        """依计划生成任务批次；已有待完成任务则直接返回（幂等）。"""
        if not self.need_regenerate(patient_id, plan.id):
            return self.get_active(patient_id, plan.id)

        raw = self.llm.generate_tasks(
            plan.plan_content or {}, {"patientId": plan.ooh_patient_id}
        )
        items = raw.get("tasks") if isinstance(raw, dict) else None
        if not items:
            return []

        period_key = self._next_period_key(patient_id, plan.id)
        # 幂等/断点续跑：仅对本批次（同一 period_key）内已落库的任务码去重，
        # 避免新批次因任务码与历史批次重名而被整体跳过。
        rows = self.db.execute(
            select(Task.task_code).where(
                Task.patient_id == patient_id,
                Task.plan_id == plan.id,
                Task.period_key == period_key,
            )
        ).all()
        existing = {r[0] for r in rows}

        due_at = datetime.now(timezone.utc) + timedelta(days=TASK_BATCH_DAYS)
        created: list[Task] = []
        seen: set[str] = set(existing)
        for item in items:
            code = item.get("taskCode")
            if not code or code in seen:
                continue
            seen.add(code)
            task = Task(
                plan_id=plan.id,
                patient_id=patient_id,
                task_code=code,
                category=item.get("category") or "其他",
                title=item.get("title") or code,
                content=item.get("content"),
                phase=item.get("phase") or "SHORT_TERM",
                frequency=item.get("frequency"),
                target=item.get("target"),
                is_must=bool(item.get("isMust")),
                status="PENDING",
                period_key=period_key,
                due_at=due_at,
            )
            self.db.add(task)
            created.append(task)
        if not created:  # 全部任务码已存在：断点续跑，直接返回现存任务
            return self.get_active(patient_id, plan.id)
        self.db.commit()
        for task in created:
            self.db.refresh(task)
        return created

    def _next_period_key(self, patient_id: int, plan_id: int) -> str:
        stmt = select(func.count(func.distinct(Task.period_key))).where(
            Task.patient_id == patient_id, Task.plan_id == plan_id
        )
        n = self.db.execute(stmt).scalar() or 0
        return f"B{n + 1}"

    # ---------- 完成 ----------
    def complete(
        self,
        task_id: int,
        value: float | None = None,
        feedback: dict | None = None,
        completed_at: datetime | None = None,
    ) -> TaskCompletion:
        task = self.db.get(Task, task_id)
        if task is None:
            raise ValueError(f"任务不存在: {task_id}")
        completion = TaskCompletion(
            task_id=task.id,
            patient_id=task.patient_id,
            completed_at=completed_at or datetime.now(timezone.utc),
            value=value,
            feedback=feedback,
        )
        task.status = "DONE"
        self.db.add(completion)
        self.db.commit()
        self.db.refresh(completion)
        return completion

    def expire_overdue(self, patient_id: int, now: datetime | None = None) -> int:
        """把已过 due_at 的待办任务标记为 EXPIRED，返回处理数量。"""
        now = now or datetime.now(timezone.utc)
        tasks = self.get_active(patient_id)
        count = 0
        for t in tasks:
            if t.due_at is None:
                continue
            due = t.due_at
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            if due < now:
                t.status = "EXPIRED"
                count += 1
        if count:
            self.db.commit()
        return count

    # ---------- 序列化 ----------
    @staticmethod
    def to_summary(task: Task) -> dict:
        return {
            "id": task.id,
            "taskCode": task.task_code,
            "category": task.category,
            "title": task.title,
            "content": task.content,
            "phase": task.phase,
            "frequency": task.frequency,
            "target": task.target,
            "isMust": task.is_must,
            "status": task.status,
            "dueAt": task.due_at.isoformat() if task.due_at else None,
        }

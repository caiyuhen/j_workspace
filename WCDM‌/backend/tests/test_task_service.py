"""TaskService：任务生成 / 过期与重生成判定 / 完成记录。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.models.patient import Patient
from app.models.plan import HealthPlan
from app.services.task_service import TaskService


class _StubLlm:
    def __init__(self, tasks: list[dict] | None = None):
        self.tasks = tasks or [
            {
                "taskCode": "T-GLU-01",
                "category": "血糖",
                "title": "每周3次空腹血糖监测",
                "content": "晨起空腹测血糖",
                "phase": "SHORT_TERM",
                "frequency": "每周3次",
                "isMust": True,
                "target": {"metric": "空腹血糖", "operator": "<", "value": 7.5},
            },
            {
                "taskCode": "T-BP-01",
                "category": "血压",
                "title": "每日早晚测血压",
                "phase": "SHORT_TERM",
                "frequency": "每日2次",
                "isMust": True,
                "target": None,
            },
            {
                "taskCode": "T-EX-01",
                "category": "运动",
                "title": "晚餐后步行30分钟",
                "phase": "SHORT_TERM",
                "frequency": "每日",
                "isMust": False,
                "target": {"metric": "步行时长", "operator": ">=", "value": 30},
            },
        ]
        self.calls = 0

    def generate_tasks(self, plan: dict, patient_context: dict | None = None) -> dict:
        self.calls += 1
        return {"tasks": self.tasks}


def _seed(db, ooh_id: int = 2001) -> tuple[Patient, HealthPlan]:
    patient = Patient(ooh_patient_id=ooh_id, phone=f"139{ooh_id:08d}", name="李四")
    db.add(patient)
    db.commit()
    db.refresh(patient)
    plan = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        status="ACTIVE",
        plan_content={"planMeta": {"title": "计划"}},
        valid_to=datetime.now(timezone.utc) + timedelta(days=90),
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return patient, plan


def test_need_regenerate_when_no_tasks(db):
    patient, plan = _seed(db)
    service = TaskService(db, _StubLlm())
    assert service.need_regenerate(patient.id, plan.id) is True


def test_generate_creates_pending_tasks(db):
    patient, plan = _seed(db)
    llm = _StubLlm()
    service = TaskService(db, llm)

    tasks = service.generate(patient.id, plan)

    assert len(tasks) == 3
    assert all(t.status == "PENDING" for t in tasks)
    assert all(t.period_key == "B1" for t in tasks)
    assert all(t.due_at is not None for t in tasks)
    assert tasks[0].is_must is True
    assert llm.calls == 1


def test_generate_is_idempotent_when_pending_exists(db):
    patient, plan = _seed(db)
    llm = _StubLlm()
    service = TaskService(db, llm)

    first = service.generate(patient.id, plan)
    second = service.generate(patient.id, plan)

    assert [t.id for t in first] == [t.id for t in second]
    assert llm.calls == 1  # 已有待办，不重复调用 LLM


def test_need_regenerate_after_all_done(db):
    patient, plan = _seed(db)
    service = TaskService(db, _StubLlm())
    tasks = service.generate(patient.id, plan)

    for t in tasks:
        service.complete(t.id, value=6.5)

    assert service.get_active(patient.id, plan.id) == []
    assert service.need_regenerate(patient.id, plan.id) is True


def test_generate_new_batch_after_all_done(db):
    patient, plan = _seed(db)
    llm = _StubLlm()
    service = TaskService(db, llm)
    tasks = service.generate(patient.id, plan)
    for t in tasks:
        service.complete(t.id)

    new_tasks = service.generate(patient.id, plan)
    assert len(new_tasks) == 3
    assert all(t.period_key == "B2" for t in new_tasks)
    assert llm.calls == 2


def test_complete_creates_completion_and_marks_done(db):
    patient, plan = _seed(db)
    service = TaskService(db, _StubLlm())
    tasks = service.generate(patient.id, plan)

    completion = service.complete(tasks[0].id, value=6.2, feedback={"note": "良好"})

    assert completion.id is not None
    assert completion.value == 6.2
    assert completion.patient_id == patient.id
    done = db.get(type(tasks[0]), tasks[0].id)
    assert done.status == "DONE"


def test_need_regenerate_when_task_overdue(db):
    patient, plan = _seed(db)
    service = TaskService(db, _StubLlm())
    service.generate(patient.id, plan)
    # 强制把所有任务置为过期时间
    for t in service.list_by_plan(patient.id, plan.id):
        t.due_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()

    assert service.need_regenerate(patient.id, plan.id) is True
    assert service.expire_overdue(patient.id) == 3
    assert service.get_active(patient.id, plan.id) == []

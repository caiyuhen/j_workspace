from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import UniqueConstraint

from app.db.models import (
    ScaleBinding,
    ScaleDefinition,
    Task,
    TaskCompletion,
)
from app.services import scale_service, task_service


def _scale_schema(form_kind=None):
    schema = {
        "questions": [
            {
                "code": "q1",
                "title": "测试题",
                "type": "single",
                "required": True,
                "options": [{"label": "无", "value": 0}, {"label": "有", "value": 1}],
            }
        ],
        "levels": [{"min": 0, "max": 1, "label": "正常", "advice": "随访"}],
    }
    if form_kind:
        schema["form_kind"] = form_kind
    return schema


def _definition(db, code="LLM-TEST", review_status="PENDING", form_kind=None):
    definition = ScaleDefinition(
        code=code,
        name="测试量表",
        version="1.0",
        source="LLM",
        dimension="心理作息",
        schema=_scale_schema(form_kind),
        is_active=True,
        review_status=review_status,
    )
    db.add(definition)
    db.flush()
    return definition


def _task(db, patient, plan, **kwargs):
    today = date.today()
    start = today - timedelta(days=1)
    end = today + timedelta(days=1)
    task = Task(
        plan_id=plan.id,
        patient_id=patient.id,
        task_code=kwargs.pop("task_code", "T-TEST"),
        category=kwargs.pop("category", "监测"),
        title=kwargs.pop("title", "每日血压监测"),
        content="记录血压",
        phase="SHORT_TERM",
        frequency=kwargs.pop("frequency", "每日"),
        target={"_taskType": "DAILY"},
        is_must=True,
        status="PENDING",
        period_key=kwargs.pop("period_key", f"{start}..{end}"),
        **kwargs,
    )
    db.add(task)
    db.flush()
    return task


def _binding(db, patient, plan, task, definition, period_key):
    binding = ScaleBinding(
        task_id=task.id,
        patient_id=patient.id,
        plan_id=plan.id,
        scale_id=definition.id,
        scale_code=definition.code,
        scale_name=definition.name,
        period_key=period_key,
        status="PENDING",
    )
    db.add(binding)
    db.flush()
    return binding


def test_pending_llm_scale_is_not_selected_or_scored_until_explicit_review(
    db, patient, plan, mongo_logs
):
    definition = _definition(db)
    task = _task(db, patient, plan, category="心理作息", title="情绪睡眠评估")

    assert scale_service.resolve_scale_for_task(db, task) is None

    binding = _binding(db, patient, plan, task, definition, task.period_key)
    with pytest.raises(scale_service.ScaleReviewRequiredError):
        scale_service.submit(db, binding.id, patient.id, {"q1": 0})

    scale_service.review_scale(
        db, definition.id, reviewer="doctor-1", approved=True, note="题目与分值已核对"
    )
    submission = scale_service.submit(db, binding.id, patient.id, {"q1": 0})
    assert submission.status == "SUBMITTED"

    audits = mongo_logs.find_documents("scale_review_audit", {"scale_id": definition.id})
    assert len(audits) == 1
    audit = audits[0]
    assert audit["reviewer"] == "doctor-1"
    assert audit["action"] == "APPROVE"
    assert audit["schema_hash"] == definition.schema_hash
    assert audit["schema_version"] == definition.version


def test_changed_schema_after_approval_blocks_scoring_until_review(db, patient, plan):
    definition = _definition(db, review_status="APPROVED")
    binding = _binding(db, patient, plan, _task(db, patient, plan), definition, date.today().isoformat())
    scale_service.review_scale(db, definition.id, reviewer="doctor-1", approved=True)
    changed = _scale_schema()
    changed["questions"][0]["title"] = "审核后被修改的题干"
    definition.schema = changed
    db.flush()

    with pytest.raises(scale_service.ScaleReviewRequiredError):
        scale_service.submit(db, binding.id, patient.id, {"q1": 0})


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (
            lambda s: s["questions"].append({**s["questions"][0], "code": "q1"}),
            "题目 code 重复",
        ),
        (
            lambda s: s["questions"][0]["options"][0].update(value="bad"),
            "选项分值",
        ),
        (
            lambda s: s["levels"].append({"min": 1, "max": 1, "label": "重叠"}),
            "等级区间",
        ),
        (
            lambda s: s["levels"].__setitem__(0, {"min": 0, "max": 0, "label": "少覆盖"}),
            "总分范围",
        ),
    ],
)
def test_approval_rejects_invalid_scoring_schema(db, patient, plan, mutate, fragment):
    definition = _definition(db)
    mutate(definition.schema)
    db.flush()

    with pytest.raises(ValueError, match=fragment):
        scale_service.review_scale(
            db, definition.id, reviewer="doctor-1", approved=True
        )


def test_llm_schema_validation_rejects_duplicate_question_code():
    data = {
        "code": "BAD", "name": "坏量表", "dimension": "心理作息",
        "schema": _scale_schema(),
    }
    data["schema"]["questions"].append({**data["schema"]["questions"][0], "code": "q1"})

    with pytest.raises(ValueError, match="题目 code 重复"):
        scale_service._validate_llm_scale(data)


def test_approval_rejects_gap_between_levels(db, patient, plan):
    definition = _definition(db)
    definition.schema["questions"].append({**definition.schema["questions"][0], "code": "q2"})
    definition.schema["levels"] = [
        {"min": 0, "max": 0, "label": "低"},
        {"min": 2, "max": 2, "label": "高"},
    ]
    db.flush()

    with pytest.raises(ValueError, match="等级区间"):
        scale_service.review_scale(
            db, definition.id, reviewer="doctor-1", approved=True
        )


def test_legacy_approved_definition_is_revalidated_before_scoring(db, patient, plan):
    definition = _definition(db, review_status="APPROVED")
    definition.reviewed_schema_hash = None
    definition.schema["levels"][0]["max"] = 0
    db.flush()
    binding = _binding(db, patient, plan, _task(db, patient, plan), definition, date.today().isoformat())

    with pytest.raises(ValueError, match="总分范围"):
        scale_service.submit(db, binding.id, patient.id, {"q1": 0})


def test_doctor_review_endpoint_uses_session_identity(db, patient, plan):
    from fastapi import HTTPException

    from app.db.models import Doctor
    from app.web.routes import api

    doctor = Doctor(name="审核医生", is_active=True)
    db.add(doctor)
    db.flush()
    definition = _definition(db)
    body = SimpleNamespace(approved=True, note="结构与临床内容已核对")
    request = SimpleNamespace(session={})

    with pytest.raises(HTTPException) as exc:
        api.review_scale_definition(definition.id, body, request, db)
    assert exc.value.status_code == 403

    request.session["doctor_id"] = doctor.id
    response = api.review_scale_definition(definition.id, body, request, db)

    assert response["success"] is True
    assert response["review_status"] == "APPROVED"
    assert definition.reviewed_by == f"doctor:{doctor.id}:审核医生"


def test_daily_monitor_binding_is_created_per_day_and_idempotent(
    db, patient, plan, monkeypatch
):
    definition = _definition(db, code="MON-T1", review_status="APPROVED", form_kind="monitor")
    task = _task(db, patient, plan)
    monkeypatch.setattr(scale_service, "resolve_scale_for_task", lambda *_a, **_k: definition)

    first = scale_service.bind_scales_for_plan(db, plan, [task])
    second = scale_service.bind_scales_for_plan(db, plan, [task])

    dates = task_service.daily_period_dates(task)
    assert len(first) == len(dates) == 3
    assert second == []
    assert {b.period_key for b in first} == {d.isoformat() for d in dates}
    scale_tasks = db.query(Task).filter(
        Task.plan_id == plan.id, Task.category == scale_service.SCALE_TASK_CATEGORY
    ).all()
    assert len(scale_tasks) == len(dates)


def test_daily_psychology_scale_remains_one_binding_for_whole_period(
    db, patient, plan, monkeypatch
):
    definition = _definition(db, code="HADS", review_status="APPROVED")
    task = _task(db, patient, plan, category="心理作息", title="情绪睡眠评估")
    monkeypatch.setattr(scale_service, "resolve_scale_for_task", lambda *_a, **_k: definition)

    bindings = scale_service.bind_scales_for_plan(db, plan, [task])
    assert len(bindings) == 1
    assert bindings[0].period_key == task.period_key


def test_daily_checkin_gate_only_requires_todays_monitor_form(db, patient, plan):
    definition = _definition(db, code="MON-T2", review_status="APPROVED", form_kind="monitor")
    task = _task(db, patient, plan)
    today = date.today().isoformat()
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    old = _binding(db, patient, plan, task, definition, yesterday)
    todays = _binding(db, patient, plan, task, definition, today)
    todays.status = "DONE"
    db.flush()

    # 昨天漏填不能阻止今天的打卡；今天的表单已完成。
    task_service.assert_monitor_ready_for_checkin(db, task.id, on_date=today)

    todays.status = "PENDING"
    db.flush()
    with pytest.raises(scale_service.ScaleGateError):
        task_service.assert_monitor_ready_for_checkin(db, task.id, on_date=today)

    old.status = "DONE"


def test_task_status_state_machine_rejects_unknown_and_illegal_transitions(db, patient, plan):
    task = _task(db, patient, plan, frequency="一次性", period_key=date.today().isoformat())
    with pytest.raises(ValueError):
        task_service.mark_task(db, task.id, patient.id, "UNKNOWN")

    task.status = "DONE"
    db.flush()
    with pytest.raises(ValueError):
        task_service.mark_task(db, task.id, patient.id, "SKIPPED")


def test_daily_checkin_sets_real_date_and_database_unique_constraint_exists(db, patient, plan):
    task = _task(db, patient, plan)
    today = date.today().isoformat()
    task_service.checkin_daily_task(db, task.id, patient.id)
    row = db.query(TaskCompletion).filter_by(task_id=task.id).one()
    assert row.checkin_date == today

    constraints = {
        tuple(c.columns.keys())
        for c in TaskCompletion.__table__.constraints
        if isinstance(c, UniqueConstraint)
    }
    assert ("task_id", "checkin_date") in constraints


def test_scale_binding_database_unique_constraint_exists():
    constraints = {
        tuple(c.columns.keys())
        for c in ScaleBinding.__table__.constraints
        if isinstance(c, UniqueConstraint)
    }
    assert ("task_id", "scale_id", "period_key") in constraints


@pytest.mark.parametrize("offset", [None, True, "abc", -1, 1.5])
def test_save_tasks_rejects_invalid_daily_offset_without_silent_today(
    db, patient, plan, offset
):
    task = {
        "taskType": "DAILY",
        "taskCode": "T-BAD-OFFSET",
        "category": "运动",
        "title": "合法标题",
        "dayOffset": offset,
    }
    with pytest.raises(ValueError, match="dayOffset"):
        task_service.save_tasks(db, plan, [task])


@pytest.mark.parametrize("scheduled_date", [None, "not-a-date", "2000-01-01"])
def test_save_tasks_rejects_invalid_event_date_without_silent_today(
    db, patient, plan, scheduled_date
):
    task = {
        "taskType": "EVENT",
        "taskCode": "T-BAD-EVENT",
        "category": "随访",
        "title": "复诊",
        "scheduledDate": scheduled_date,
    }
    with pytest.raises(ValueError, match="scheduledDate"):
        task_service.save_tasks(db, plan, [task])

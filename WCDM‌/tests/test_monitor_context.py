"""健康评估 prompt 纳入近期监测记录表实测值的服务层测试。"""
from datetime import datetime, timezone

from app.db.models import ScaleBinding, ScaleDefinition, ScaleSubmission
from app.services import conversation_service, monitor_service
from conftest import make_task


def _monitor_definition(db, code="MON-TTEST1"):
    definition = ScaleDefinition(
        code=code,
        name="每日监测记录表",
        version="1.0",
        source="LLM",
        dimension="监测",
        schema={
            "form_kind": monitor_service.MONITOR_FORM_KIND,
            "fields": [
                {"code": "f_blood_pressure", "label": "血压", "type": "text", "unit": "mmHg"},
                {"code": "f_body_temperature", "label": "体温", "type": "number", "unit": "℃"},
                {"code": "f_abnormal", "label": "本次监测是否存在异常", "type": "single",
                 "options": [{"label": "正常", "value": 0}, {"label": "异常", "value": 1}]},
            ],
        },
    )
    db.add(definition)
    db.flush()
    return definition


def _psych_definition(db, code="HADS-TEST"):
    definition = ScaleDefinition(
        code=code,
        name="医院焦虑抑郁量表",
        version="1.0",
        source="SEED",
        dimension="心理作息",
        schema={
            "questions": [{"code": "q1", "title": "紧张", "type": "number", "required": True}],
            "score": {}, "levels": [],
        },
    )
    db.add(definition)
    db.flush()
    return definition


def _binding(db, patient, plan, definition, seq):
    task = make_task(db, patient, plan, "监测", f"监测任务{seq}")
    db.flush()
    binding = ScaleBinding(
        task_id=task.id,
        patient_id=patient.id,
        plan_id=plan.id,
        scale_id=definition.id,
        scale_code=definition.code,
        scale_name=definition.name,
        period_key="2026-11-24..2026-11-30",
        status="DONE",
    )
    db.add(binding)
    db.flush()
    return binding


def _submission(db, patient, binding, definition, answers, status="SUBMITTED"):
    sub = ScaleSubmission(
        binding_id=binding.id,
        task_id=binding.task_id,
        patient_id=patient.id,
        scale_id=definition.id,
        status=status,
        submitted_at=datetime.now(timezone.utc) if status == "SUBMITTED" else None,
        answers=answers,
    )
    db.add(sub)
    db.flush()
    return sub


def test_monitor_records_enter_prompt_block(db, patient, plan):
    definition = _monitor_definition(db)
    binding = _binding(db, patient, plan, definition, 1)
    _submission(db, patient, binding, definition,
                {"f_blood_pressure": "178/110", "f_body_temperature": "39", "f_abnormal": 1})

    block = conversation_service._format_recent_monitor_records(db, patient.id)

    assert "近期监测记录实测值" in block
    assert "血压" in block and "178/110 mmHg" in block
    assert "体温" in block and "39 ℃" in block
    # single 选项 value 被还原为中文文案
    assert "异常" in block
    # 异常预警指令存在
    assert "就医警示" in block


def test_no_submission_returns_empty(db, patient):
    assert conversation_service._format_recent_monitor_records(db, patient.id) == ""


def test_psych_scale_excluded_from_monitor_block(db, patient, plan):
    psych = _psych_definition(db)
    binding = _binding(db, patient, plan, psych, 2)
    _submission(db, patient, binding, psych, {"q1": 2})

    # 只有心理量表、没有监测记录时，数据块应为空（心理量表不纳入）
    assert conversation_service._format_recent_monitor_records(db, patient.id) == ""


def test_draft_submission_excluded(db, patient, plan):
    definition = _monitor_definition(db, code="MON-TTEST2")
    binding = _binding(db, patient, plan, definition, 3)
    _submission(db, patient, binding, definition,
                {"f_blood_pressure": "120/80"}, status="DRAFT")

    assert conversation_service._format_recent_monitor_records(db, patient.id) == ""

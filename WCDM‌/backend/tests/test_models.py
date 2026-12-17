import pytest
from sqlalchemy.exc import IntegrityError

from app.models import (
    HealthPlan,
    Patient,
    PlanGoal,
    PlanGoalTarget,
    PromptTemplate,
    Task,
)


def test_patient_and_plan_persist(db):
    patient = Patient(ooh_patient_id=123, phone="13800000000")
    db.add(patient)
    db.commit()
    assert patient.id is not None

    plan = HealthPlan(patient_id=patient.id, ooh_patient_id=123, title="健康管理计划")
    plan.goals.append(
        PlanGoal(goal_code="ST-1", phase="SHORT_TERM", type="BEHAVIORAL", category="用药与监测")
    )
    db.add(plan)
    db.commit()

    assert plan.id is not None
    assert plan.goals[0].id is not None

    plan.goals[0].targets.append(
        PlanGoalTarget(metric="空腹血糖", code="GLU_FASTING", operator="<", value=7.5, unit="mmol/L")
    )
    db.commit()
    assert plan.goals[0].targets[0].id is not None


def test_task_unique_batch(db):
    patient = Patient(ooh_patient_id=200)
    db.add(patient)
    db.commit()
    plan = HealthPlan(patient_id=patient.id, ooh_patient_id=200)
    db.add(plan)
    db.commit()

    db.add(Task(plan_id=plan.id, patient_id=patient.id, task_code="T1", category="血糖",
                title="测血糖", period_key="2026-11"))
    db.commit()

    db.add(Task(plan_id=plan.id, patient_id=patient.id, task_code="T1", category="血糖",
                title="测血糖", period_key="2026-11"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_prompt_scene_version_unique(db):
    db.add(PromptTemplate(scene="chat", name="v1", content="x", version=1))
    db.commit()
    db.add(PromptTemplate(scene="chat", name="v1-dup", content="y", version=1))
    with pytest.raises(IntegrityError):
        db.commit()

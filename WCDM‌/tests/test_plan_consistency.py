"""患者投影、开放接口计划更新与状态治理的聚焦回归测试。"""
from __future__ import annotations

import copy
import uuid

import pytest
from sqlalchemy import select

from app.adapters.ooh.client import OOHError
from app.db.models import (
    Doctor,
    HealthPlan,
    Patient,
    PlanBaselineMetric,
    PlanDiagnosis,
    PlanDoctor,
    PlanGoal,
    PlanGoalTarget,
    PlanNutritionRule,
)
from app.services import (
    doctor_plan_service,
    patient_service,
    plan_service,
    roadmap_service,
)


def _make_patient(db, ooh_patient_id: int) -> Patient:
    patient = Patient(ooh_patient_id=ooh_patient_id, name="一致性测试患者")
    db.add(patient)
    db.flush()
    return patient


def _make_plan_content(description: str = "旧目标") -> dict:
    return {
        "planMeta": {"title": "一致性测试计划"},
        "basicHealthAssessment": {
            "baselineMetrics": {
                "glucose": {
                    "code": "GLU",
                    "name": "血糖",
                    "value": 6.1,
                    "unit": "mmol/L",
                }
            },
            "diagnoses": [{"disease": "旧诊断", "detail": "旧依据"}],
        },
        "goalSettingSMART": {
            "shortTerm": {
                "phase": "SHORT_TERM",
                "period": "7天",
                "goals": [
                    {
                        "goalCode": "G-OLD",
                        "type": "BEHAVIORAL",
                        "category": "监测",
                        "description": description,
                        "targets": [
                            {
                                "metric": "空腹血糖",
                                "code": "GLU",
                                "operator": "<",
                                "value": 7.0,
                                "unit": "mmol/L",
                            }
                        ],
                    }
                ],
            }
        },
        "coreExecutionPlan": {},
    }


def _save_initial_plan(db, patient: Patient, content: dict) -> HealthPlan:
    return plan_service.save_plan(
        db,
        patient.id,
        patient.ooh_patient_id,
        content,
        trace_id=f"test-plan-consistency-{uuid.uuid4().hex}",
    )


def _goal_targets(db, plan_id: int):
    return db.scalars(
        select(PlanGoalTarget)
        .join(PlanGoal, PlanGoal.id == PlanGoalTarget.goal_id)
        .where(PlanGoal.plan_id == plan_id)
    ).all()


def test_missing_goal_codes_are_stable_unique_and_written_back_to_json(db, patient):
    content = _make_plan_content("目标一")
    goals = content["goalSettingSMART"]["shortTerm"]["goals"]
    goals[0].pop("goalCode")
    second = copy.deepcopy(goals[0])
    second["description"] = "目标二"
    second["targets"] = []
    goals.append(second)
    fresh_content = copy.deepcopy(content)

    plan = _save_initial_plan(db, patient, content)
    rows = db.scalars(
        select(PlanGoal).where(PlanGoal.plan_id == plan.id).order_by(PlanGoal.id)
    ).all()
    assert len(rows) == 2
    codes = [row.goal_code for row in rows]
    assert all(codes) and len(set(codes)) == 2

    raw_goals = plan.plan_content["goalSettingSMART"]["shortTerm"]["goals"]
    assert [g["goalCode"] for g in raw_goals] == codes

    # 等价的新计划（如反序列化后的另一次生成）必须得到相同编码，不能使用 id(g)。
    other = _save_initial_plan(db, patient, copy.deepcopy(fresh_content))
    other_rows = db.scalars(
        select(PlanGoal).where(PlanGoal.plan_id == other.id).order_by(PlanGoal.id)
    ).all()
    assert [row.goal_code for row in other_rows] == codes


def test_save_plan_sends_same_goal_codes_to_ooh_and_goal_table(db, patient):
    content = _make_plan_content("外发目标")
    content["goalSettingSMART"]["shortTerm"]["goals"][0].pop("goalCode")
    sent_payloads = []

    class OOHRecorder:
        def save_plan(self, ooh_patient_id, plan_content):
            sent_payloads.append(copy.deepcopy(plan_content))
            return 88001

    plan = plan_service.save_plan(
        db,
        patient.id,
        patient.ooh_patient_id,
        content,
        trace_id=f"test-ooh-goal-code-{uuid.uuid4().hex}",
        ooh=OOHRecorder(),
    )

    rows = db.scalars(
        select(PlanGoal).where(PlanGoal.plan_id == plan.id).order_by(PlanGoal.id)
    ).all()
    sent_goals = sent_payloads[0]["goalSettingSMART"]["shortTerm"]["goals"]
    assert [goal["goalCode"] for goal in sent_goals] == [row.goal_code for row in rows]
    assert plan.ooh_plan_id == 88001


@pytest.mark.parametrize(
    ("phase_key", "goal_phase", "expected_phase"),
    [
        ("midLongTerm", None, "MID_LONG_TERM"),
        ("longTerm", "长期", "LONG_TERM"),
    ],
)
def test_save_plan_normalizes_goal_phase_and_type_for_ooh_and_table(
    db, patient, phase_key, goal_phase, expected_phase
):
    content = {
        "goalSettingSMART": {
            phase_key: {
                "period": "30天",
                "goals": [{
                    **({"phase": goal_phase} if goal_phase else {}),
                    "category": "监测",
                    "description": "阶段字段需要统一",
                    "targets": [],
                }],
            },
        },
    }
    sent_payloads = []

    class OOHRecorder:
        def save_plan(self, ooh_patient_id, plan_content):
            sent_payloads.append(copy.deepcopy(plan_content))
            return 88002

    plan = plan_service.save_plan(
        db,
        patient.id,
        patient.ooh_patient_id,
        content,
        trace_id=f"test-ooh-goal-phase-{uuid.uuid4().hex}",
        ooh=OOHRecorder(),
    )

    row = db.query(PlanGoal).filter(PlanGoal.plan_id == plan.id).one()
    sent_goal = sent_payloads[0]["goalSettingSMART"][phase_key]["goals"][0]
    assert sent_goal["phase"] == row.phase == expected_phase
    assert sent_goal["type"] == row.type == "BEHAVIORAL"


def test_save_plan_explicitly_sends_required_projection_defaults_to_ooh(db, patient):
    content = {
        "basicHealthAssessment": {
            "baselineMetrics": {"GLU": {"value": 6.1}},
        },
        "goalSettingSMART": {
            "shortTerm": {
                "goals": [{
                    "description": "靶值缺少指标",
                    "targets": [{}],
                }],
            },
        },
        "coreExecutionPlan": {
            "nutritionManagement": {
                "rules": [{"rule": "控制总热量"}],
            },
        },
    }
    sent_payloads = []

    class OOHRecorder:
        def save_plan(self, ooh_patient_id, plan_content):
            sent_payloads.append(copy.deepcopy(plan_content))
            return 88003

    plan = plan_service.save_plan(
        db,
        patient.id,
        patient.ooh_patient_id,
        content,
        trace_id=f"test-ooh-required-defaults-{uuid.uuid4().hex}",
        ooh=OOHRecorder(),
    )

    sent = sent_payloads[0]
    metric = sent["basicHealthAssessment"]["baselineMetrics"]["GLU"]
    target = sent["goalSettingSMART"]["shortTerm"]["goals"][0]["targets"][0]
    rule = sent["coreExecutionPlan"]["nutritionManagement"]["rules"][0]
    baseline_row = db.query(PlanBaselineMetric).filter(
        PlanBaselineMetric.plan_id == plan.id
    ).one()
    target_row = _goal_targets(db, plan.id)[0]
    nutrition_row = db.query(PlanNutritionRule).filter(
        PlanNutritionRule.plan_id == plan.id
    ).one()

    assert (metric["code"], metric["name"]) == (
        baseline_row.code, baseline_row.name
    ) == ("GLU", "GLU")
    assert target["metric"] == target_row.metric == ""
    assert rule["item"] == nutrition_row.item == "控制总热量"


def test_patient_diseases_merge_and_deduplicate_current_snapshot(db):
    patient = patient_service.upsert_patient(
        db, 991700101, {"NAME": "一致性测试患者"}
    )
    patient.diseases = ["旧诊断"]
    db.flush()

    patient = patient_service.upsert_patient(
        db,
        patient.ooh_patient_id,
        {"NAME": "一致性测试患者"},
        {
            "diagnoses": [{"disease": "胃癌"}, {"disease": "贫血"}],
            "highRiskDiseases": [{"disease": "贫血"}, {"disease": "骨髓抑制"}],
        },
    )

    assert patient.diseases == ["胃癌", "贫血", "骨髓抑制"]


def test_patient_diseases_explicit_empty_snapshot_clears(db):
    patient = patient_service.upsert_patient(
        db, 991700102, {"NAME": "一致性测试患者"}
    )
    patient.diseases = ["旧诊断"]
    db.flush()

    patient = patient_service.upsert_patient(
        db,
        patient.ooh_patient_id,
        {"NAME": "一致性测试患者"},
        {"diagnoses": [], "highRiskDiseases": []},
    )

    assert patient.diseases == []


def test_patient_diseases_missing_snapshot_keys_preserve_old_value(db):
    patient = patient_service.upsert_patient(
        db, 991700103, {"NAME": "一致性测试患者"}
    )
    patient.diseases = ["旧诊断"]
    db.flush()

    for structured in (None, {}, {"dataGaps": []}):
        patient = patient_service.upsert_patient(
            db,
            patient.ooh_patient_id,
            {"NAME": "一致性测试患者"},
            structured,
        )
        assert patient.diseases == ["旧诊断"]


@pytest.mark.parametrize("mode", ["DRAFT", "PUBLISHED"])
def test_openapi_goal_update_rebuilds_goal_diagnosis_and_baseline(db, mode):
    patient = _make_patient(db, 991700201 if mode == "DRAFT" else 991700202)
    plan = _save_initial_plan(db, patient, _make_plan_content())
    content = _make_plan_content("修改后的目标")
    content["basicHealthAssessment"]["baselineMetrics"]["glucose"]["value"] = 7.2
    content["basicHealthAssessment"]["diagnoses"] = [
        {"disease": "新诊断", "detail": "新依据"}
    ]
    goals = content["goalSettingSMART"]["shortTerm"]["goals"]
    goals.append(
        {
            "goalCode": "G-NEW",
            "type": "MEASURABLE",
            "category": "运动",
            "description": "新增目标",
            "targets": [{"metric": "步数", "operator": ">=", "value": 6000}],
        }
    )

    roadmap_service.update_plan(
        db,
        patient.ooh_patient_id,
        "tester",
        mode,
        {"title": "更新后的计划", "planContent": content},
    )

    updated_goals = db.scalars(
        select(PlanGoal).where(PlanGoal.plan_id == plan.id)
    ).all()
    assert {goal.description for goal in updated_goals} == {"修改后的目标", "新增目标"}
    assert len(_goal_targets(db, plan.id)) == 2

    diagnoses = db.scalars(
        select(PlanDiagnosis).where(PlanDiagnosis.plan_id == plan.id)
    ).all()
    assert [diagnosis.disease for diagnosis in diagnoses] == ["新诊断"]

    baselines = db.scalars(
        select(PlanBaselineMetric).where(PlanBaselineMetric.plan_id == plan.id)
    ).all()
    assert len(baselines) == 1
    assert baselines[0].value == 7.2


def test_blood_pressure_projection_keeps_decimal_precision(db):
    patient = _make_patient(db, 991700209)
    plan = _save_initial_plan(db, patient, _make_plan_content())
    content = {
        "basicHealthAssessment": {
            "baselineMetrics": {
                "bloodPressure": {
                    "code": "BP",
                    "name": "血压",
                    "systolic": 114.64,
                    "diastolic": 61.88,
                }
            }
        }
    }

    plan_service._persist_subtables(db, plan.id, content)
    db.flush()

    row = db.scalar(
        select(PlanBaselineMetric).where(
            PlanBaselineMetric.plan_id == plan.id,
            PlanBaselineMetric.code == "BP",
        )
    )
    assert row is not None
    assert row.systolic == 114.64
    assert row.diastolic == 61.88


def test_openapi_clearing_goals_and_assessment_removes_projection_rows(db):
    patient = _make_patient(db, 991700203)
    plan = _save_initial_plan(db, patient, _make_plan_content())
    content = {
        "basicHealthAssessment": {
            "baselineMetrics": {},
            "diagnoses": [],
        },
        "goalSettingSMART": {"shortTerm": {"goals": []}},
        "coreExecutionPlan": {},
    }

    roadmap_service.update_plan(
        db,
        patient.ooh_patient_id,
        "tester",
        "DRAFT",
        {"title": "清空后的计划", "planContent": content},
    )

    assert db.scalars(select(PlanGoal).where(PlanGoal.plan_id == plan.id)).all() == []
    assert _goal_targets(db, plan.id) == []
    assert db.scalars(
        select(PlanDiagnosis).where(PlanDiagnosis.plan_id == plan.id)
    ).all() == []
    assert db.scalars(
        select(PlanBaselineMetric).where(PlanBaselineMetric.plan_id == plan.id)
    ).all() == []


def test_openapi_publish_archives_previous_active_plan(db):
    patient = _make_patient(db, 991700204)
    previous = _save_initial_plan(db, patient, _make_plan_content("旧生效目标"))
    current = _save_initial_plan(db, patient, _make_plan_content("待发布目标"))
    previous.status = "ACTIVE"
    db.flush()

    roadmap_service.update_plan(
        db,
        patient.ooh_patient_id,
        "tester",
        "PUBLISHED",
        {"title": "开放接口发布", "planContent": _make_plan_content("待发布目标")},
    )

    db.expire_all()
    assert db.get(HealthPlan, previous.id).status == "ARCHIVED"
    assert db.get(HealthPlan, current.id).status == "ACTIVE"


def test_publish_archives_other_active_plan_before_activating_current(db):
    patient = _make_patient(db, 991700301)
    doctor = Doctor(name="一致性测试医生", is_active=True)
    db.add(doctor)
    db.flush()

    plans = []
    for index in range(2):
        plan = HealthPlan(
            patient_id=patient.id,
            ooh_patient_id=patient.ooh_patient_id,
            title=f"待发布计划 {index + 1}",
            status="DRAFT",
            confirmation="PENDING",
            version="v1",
            source="agent",
            plan_content={},
        )
        db.add(plan)
        db.flush()
        db.add(PlanDoctor(plan_id=plan.id, doctor_id=doctor.id, role="OWNER"))
        plans.append(plan)
    db.flush()

    doctor_plan_service.publish(db, plans[0], doctor)
    doctor_plan_service.publish(db, plans[1], doctor)
    db.expire_all()

    statuses = dict(
        db.execute(
            select(HealthPlan.id, HealthPlan.status).where(
                HealthPlan.patient_id == patient.id
            )
        ).all()
    )
    assert statuses[plans[0].id] == "ARCHIVED"
    assert statuses[plans[1].id] == "ACTIVE"
    assert list(statuses.values()).count("ACTIVE") == 1


def test_ooh_error_maps_to_50301(monkeypatch):
    def fail(*args, **kwargs):
        raise OOHError("OOH 不可达")

    monkeypatch.setattr(roadmap_service.auto_refresh_service, "ensure_refresh", fail)

    with pytest.raises(roadmap_service.OpenApiError) as caught:
        roadmap_service.trigger_generation(991700401)

    assert caught.value.code == roadmap_service.ERR_OOH_UNAVAILABLE
    assert caught.value.http_status == 503


def test_plain_runtime_error_still_maps_to_50001(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("内部处理失败")

    monkeypatch.setattr(roadmap_service.auto_refresh_service, "ensure_refresh", fail)

    with pytest.raises(roadmap_service.OpenApiError) as caught:
        roadmap_service.trigger_generation(991700402)

    assert caught.value.code == roadmap_service.ERR_GENERATE_FAILED
    assert caught.value.http_status == 500

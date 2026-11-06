"""AssessService + ChartService：疾病感知多维评估、分级、图表 option。"""
from __future__ import annotations

from datetime import datetime, timezone

from app.models.patient import Patient
from app.models.plan import HealthPlan
from app.models.task import Task, TaskCompletion
from app.services.assess_service import AssessService, level_of, map_dimension
from app.services.chart_service import ChartService
from app.services.disease_profile import (
    dimension_names,
    normalize_diseases,
    resolve_dimensions,
)

_DIM_TASKS = [
    ("血糖", "T-GLU"),
    ("血压", "T-BP"),
    ("体重", "T-BMI"),
    ("用药", "T-MED"),
    ("运动", "T-EX"),
    ("饮食", "T-DIET"),
    ("心理作息", "T-SLEEP"),
]


def test_map_dimension():
    assert map_dimension("血糖") == "血糖"
    assert map_dimension("血压监测") == "血压"
    assert map_dimension("用药") == "用药依从"
    assert map_dimension("运动") == "运动"
    assert map_dimension("饮食") == "饮食"
    assert map_dimension("心理作息") == "心理作息"
    assert map_dimension("体重") == "体重BMI"
    assert map_dimension("未知分类") is None


def test_map_dimension_respects_dimension_filter():
    # 肿瘤档案不评估血糖，任务不应被归入任何维度
    assert map_dimension("血糖", ["用药依从", "治疗依从"]) is None
    # 靶向治疗归类到肿瘤专有的「治疗依从」，而非「用药依从」
    assert map_dimension("靶向药", ["用药依从", "治疗依从"]) == "治疗依从"
    assert map_dimension("复查随访", ["复查随访与检验", "关键指标监测"]) == "复查随访与检验"


def test_level_of():
    assert level_of(95) == "优"
    assert level_of(80) == "良"
    assert level_of(65) == "中"
    assert level_of(40) == "差"


def test_normalize_diseases():
    assert normalize_diseases(["糖尿病", "hypertension", "未知"]) == [
        "diabetes",
        "hypertension",
    ]
    assert normalize_diseases(["tumor", "肿瘤"]) == ["tumor"]
    assert normalize_diseases(None) == []


def test_resolve_dimensions_base_only():
    dims = resolve_dimensions(None)
    assert [name for name, _ in dims] == ["用药依从", "运动", "饮食", "心理作息"]
    assert round(sum(w for _, w in dims), 4) == 1.0


def test_resolve_dimensions_multi_disease_dedup():
    names = dimension_names(["diabetes", "hypertension"])
    # 糖尿病与高血压都含体重BMI，需去重
    assert names == ["用药依从", "运动", "饮食", "心理作息", "血糖", "体重BMI", "血压"]

    tumor = dimension_names(["tumor"])
    assert tumor == [
        "用药依从",
        "运动",
        "饮食",
        "心理作息",
        "治疗依从",
        "症状管理",
        "复查随访与检验",
        "营养与体重",
        "关键指标监测",
    ]


def _seed(
    db,
    ooh_id: int = 3001,
    completed_categories: set[str] | None = None,
    diseases: list[str] | None = None,
):
    completed_categories = completed_categories or set()
    patient = Patient(
        ooh_patient_id=ooh_id,
        phone=f"137{ooh_id:08d}",
        name="王五",
        diseases=diseases,
    )
    db.add(patient)
    db.commit()
    db.refresh(patient)
    plan = HealthPlan(patient_id=patient.id, ooh_patient_id=ooh_id, status="ACTIVE")
    db.add(plan)
    db.commit()
    db.refresh(plan)

    now = datetime.now(timezone.utc)
    for category, code in _DIM_TASKS:
        task = Task(
            plan_id=plan.id,
            patient_id=patient.id,
            task_code=code,
            category=category,
            title=f"{category}任务",
            status="DONE" if category in completed_categories else "PENDING",
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        if category in completed_categories:
            db.add(
                TaskCompletion(
                    task_id=task.id,
                    patient_id=patient.id,
                    completed_at=now,
                    value=1.0,
                )
            )
    db.commit()
    return patient, plan


def test_evaluate_all_completed(db):
    patient, plan = _seed(
        db,
        completed_categories={c for c, _ in _DIM_TASKS},
        diseases=["diabetes", "hypertension"],
    )
    service = AssessService(db)

    assessment = service.evaluate(patient.id, plan.id, period="weekly")

    assert assessment.id is not None
    # 基础集 4 项 + 糖尿病 2 项 + 高血压 1 项（体重BMI 去重）
    assert len(assessment.dimensions) == 7
    assert assessment.total_score == 100.0
    assert assessment.level == "优"
    for d in assessment.dimensions:
        assert d["score"] == 100.0


def test_evaluate_weight_renormalized(db):
    """维度集随疾病变化，权重按当前维度集归一化（不再被缺失维度压到 80 分上限）。"""
    patient, plan = _seed(db, completed_categories={"血糖"}, diseases=["diabetes"])
    service = AssessService(db)

    assessment = service.evaluate(patient.id, plan.id, period="weekly")
    scores = {d["dimension"]: d["score"] for d in assessment.dimensions}

    assert len(assessment.dimensions) == 6
    assert scores["血糖"] == 100.0
    assert scores["用药依从"] == 0.0
    # 血糖固有权重 0.20 / 维度集总权重 0.82
    assert assessment.total_score == 24.4
    assert assessment.level == "差"


def test_evaluate_disease_scoped_tasks_ignored(db):
    """肿瘤档案下，非档案维度的任务（血糖/血压）不计入评估。"""
    patient, plan = _seed(db, completed_categories={"血糖", "血压"}, diseases=["tumor"])
    assessment = AssessService(db).evaluate(patient.id, plan.id, period="weekly")
    scores = {d["dimension"]: d["score"] for d in assessment.dimensions}

    assert "血糖" not in scores and "血压" not in scores
    assert len(scores) == 9  # 基础集 4 项 + 肿瘤增量 5 项
    assert scores["用药依从"] == 0.0  # 用药任务未完成
    # 有任务的 4 维均 0 分，其余 5 维取中性分 60：60 * (归一化权重 0.6)
    assert assessment.total_score == 36.0


def test_evaluate_no_tasks_neutral(db):
    patient = Patient(ooh_patient_id=3999, phone="13700003999", name="赵六")
    db.add(patient)
    db.commit()
    db.refresh(patient)

    assessment = AssessService(db).evaluate(patient.id, None, period="weekly")

    assert len(assessment.dimensions) == 4  # 无疾病标签 → 仅基础集
    assert all(d["score"] == 60.0 for d in assessment.dimensions)
    assert assessment.total_score == 60.0
    assert assessment.level == "中"


def test_radar_option_structure(db):
    patient, plan = _seed(
        db,
        completed_categories={c for c, _ in _DIM_TASKS},
        diseases=["diabetes", "hypertension"],
    )
    assessment = AssessService(db).evaluate(patient.id, plan.id)

    option = ChartService.radar_option(assessment)

    assert option["series"][0]["type"] == "radar"
    assert len(option["radar"]["indicator"]) == 7
    assert len(option["series"][0]["data"][0]["value"]) == 7


def test_completion_option_structure(db):
    patient, plan = _seed(db, completed_categories={"血糖", "血压"}, diseases=["diabetes"])
    assessment = AssessService(db).evaluate(patient.id, plan.id)

    option = ChartService.completion_option(assessment)

    assert option["series"][0]["type"] == "bar"
    names = option["xAxis"]["data"]
    rates = option["series"][0]["data"]
    assert len(names) == len(rates) == 6
    idx = names.index("血糖")
    assert rates[idx] == 100.0


def test_dashboard_returns_three_charts(db):
    patient, plan = _seed(db, completed_categories={"血糖"}, diseases=["diabetes"])
    chart = ChartService(db)

    result = chart.dashboard(patient.id, plan.id)

    assert set(result["charts"].keys()) == {"radar", "completion", "trend"}
    assert result["assessment"]["totalScore"] is not None
    assert result["charts"]["trend"]["series"][0]["type"] == "line"


def test_task_completion_summary(db):
    patient, plan = _seed(db, completed_categories={"血糖", "血压"}, diseases=["diabetes"])
    summary = ChartService(db).task_completion_summary(patient.id, plan.id)

    assert summary["total"] == 7
    assert summary["done"] == 2
    assert summary["rate"] == round(2 / 7 * 100, 1)

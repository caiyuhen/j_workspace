"""计划 LOOP 校验 + 人工确认 + 严格阻塞 的专项用例。

覆盖：
- validate_plan 确定性规则；
- LOOP：带问题清单回灌重生成、触达上限直接报错不落库；
- confirm：确认生效 / 驳回归档并带意见重生成 / 重复处理与非法结论；
- API：待确认列表、确认回调、未确认时任务与评估被阻塞、内部密钥鉴权。
"""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.llm.mock import plan_content
from app.adapters.ooh.provider import MockOohProvider
from app.config import get_settings
from app.main import app
from app.models.patient import Patient
from app.models.plan import HealthPlan
from app.services.plan_service import PlanService
from app.services.plan_validator import validate_plan

client = TestClient(app)


# ---------------- validate_plan 单元规则 ----------------

def _valid_plan() -> dict:
    return copy.deepcopy(plan_content())


def test_validate_plan_accepts_mock_plan():
    assert validate_plan(_valid_plan()) == []


def test_validate_plan_reports_missing_blocks():
    issues = validate_plan({"planMeta": {"title": "x"}})
    for block in ("basicHealthAssessment", "goalSettingSMART", "coreExecutionPlan",
                  "trackingAndAdjustment"):
        assert any(block in i for i in issues)


def test_validate_plan_requires_baseline_metrics():
    content = _valid_plan()
    content["basicHealthAssessment"]["baselineMetrics"] = {}
    assert any("基线指标" in i for i in validate_plan(content))


def test_validate_plan_requires_diagnoses_when_diseases_present():
    content = _valid_plan()
    content["basicHealthAssessment"]["diagnoses"] = []
    assert any("diagnoses" in i for i in validate_plan(content, ["diabetes"]))


def test_validate_plan_requires_measurable_goal_targets():
    content = _valid_plan()
    for phase in ("midShortTerm", "midLongTerm", "longTerm"):
        content["goalSettingSMART"][phase]["goals"] = []
    content["goalSettingSMART"]["shortTerm"]["goals"] = [
        {"id": "ST-X", "type": "measurable", "description": "无靶值"}
    ]
    assert any("缺少 targets" in i for i in validate_plan(content))


def test_validate_plan_requires_target_fields():
    content = _valid_plan()
    for phase in ("midShortTerm", "midLongTerm", "longTerm"):
        content["goalSettingSMART"][phase]["goals"] = []
    content["goalSettingSMART"]["shortTerm"]["goals"] = [
        {"id": "ST-Y", "type": "measurable", "targets": [{"metric": "空腹血糖"}]}
    ]
    issues = validate_plan(content)
    assert any("缺少字段" in i for i in issues)


def test_validate_plan_requires_nutrition_and_exercise():
    content = _valid_plan()
    content["coreExecutionPlan"]["nutritionManagement"]["rules"] = []
    content["coreExecutionPlan"]["exercisePlan"] = None
    issues = validate_plan(content)
    assert any("nutritionManagement" in i for i in issues)
    assert any("exercisePlan" in i for i in issues)


# ---------------- LOOP 重生成 ----------------

class _SequencedLlm:
    """按序返回不同计划内容的 LLM 桩，并记录每次 feedback。"""

    def __init__(self, contents: list[dict]):
        self.contents = contents
        self.calls: list[list[str] | None] = []

    def generate_plan(
        self, patient_context: dict, feedback: list[str] | None = None, on_retry=None
    ) -> dict:
        self.calls.append(feedback)
        idx = min(len(self.calls) - 1, len(self.contents) - 1)
        return copy.deepcopy(self.contents[idx])


def _patient(db, ooh_id: int) -> Patient:
    p = Patient(
        ooh_patient_id=ooh_id,
        phone=f"139{ooh_id:08d}",
        name="李四",
        diseases=["diabetes", "hypertension"],
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _invalid_plan() -> dict:
    """结构合法（可通过 Pydantic）但缺少风险识别，触发 LOOP 校验失败。"""
    content = plan_content()
    content["basicHealthAssessment"]["riskIdentification"] = []
    return content


def test_loop_retries_with_feedback_until_valid(db):
    patient = _patient(db, 7001)
    llm = _SequencedLlm([_invalid_plan(), plan_content()])
    plan = PlanService(db, llm, MockOohProvider()).generate(patient.id)

    assert len(llm.calls) == 2
    assert llm.calls[0] is None  # 首次无反馈
    assert any("riskIdentification" in i for i in llm.calls[1])  # 问题清单回灌
    assert plan.validation_log == [
        {"attempt": 1, "issues": ["basicHealthAssessment.riskIdentification 为空"]},
        {"attempt": 2, "issues": []},
    ]
    assert plan.status == "DRAFT"
    assert plan.confirmation == "PENDING"
    assert plan.version == "v1"


def test_loop_raises_after_max_revisions_without_persisting(db):
    """连续校验不通过达上限：直接报错且不落库，不做兜底落草稿。"""
    patient = _patient(db, 7002)
    llm = _SequencedLlm([_invalid_plan()])  # 始终不通过
    service = PlanService(db, llm, MockOohProvider())

    limit = get_settings().plan_max_revisions
    with pytest.raises(RuntimeError, match="校验未通过"):
        service.generate(patient.id)

    assert len(llm.calls) == limit
    rows = (
        db.execute(select(HealthPlan).where(HealthPlan.patient_id == patient.id))
        .scalars()
        .all()
    )
    assert rows == []


# ---------------- 人工确认 ----------------

def test_confirm_makes_plan_active(db):
    patient = _patient(db, 7003)
    service = PlanService(db, _SequencedLlm([plan_content()]), MockOohProvider())
    plan = service.generate(patient.id)

    assert service.get_active_plan(patient.id) is None  # 待确认被阻塞

    confirmed = service.confirm(plan.id, "CONFIRMED", reviewer="医护A", comment="同意执行")
    assert confirmed.status == "ACTIVE"
    assert confirmed.confirmation == "CONFIRMED"
    assert "人工确认" in confirmed.note and "医护A" in confirmed.note
    assert service.get_active_plan(patient.id).id == plan.id


def test_confirm_rejected_archives_and_regenerates(db):
    patient = _patient(db, 7004)
    llm = _SequencedLlm([plan_content(), plan_content()])
    service = PlanService(db, llm, MockOohProvider())
    old = service.generate(patient.id)

    new = service.confirm(old.id, "REJECTED", reviewer="医护B", comment="目标过于宽泛")

    db.refresh(old)
    assert old.status == "ARCHIVED"
    assert old.confirmation == "REJECTED"
    assert new.id != old.id
    assert new.status == "DRAFT"
    assert new.confirmation == "PENDING"
    assert new.version == "v2"
    # 驳回意见回灌重生成
    assert llm.calls[-1] and "目标过于宽泛" in llm.calls[-1][0]


def test_confirm_twice_raises(db):
    patient = _patient(db, 7005)
    service = PlanService(db, _SequencedLlm([plan_content()]), MockOohProvider())
    plan = service.generate(patient.id)
    service.confirm(plan.id, "CONFIRMED")
    with pytest.raises(ValueError):
        service.confirm(plan.id, "CONFIRMED")


def test_confirm_invalid_decision_raises(db):
    patient = _patient(db, 7006)
    service = PlanService(db, _SequencedLlm([plan_content()]), MockOohProvider())
    plan = service.generate(patient.id)
    with pytest.raises(ValueError):
        service.confirm(plan.id, "MAYBE")


# ---------------- API：待确认列表 / 确认回调 / 阻塞 / 内部密钥 ----------------

def _login(phone: str, diseases: list[str] | None = None) -> dict:
    payload: dict = {"phone": phone, "name": "测试患者"}
    if diseases is not None:
        payload["diseases"] = diseases
    resp = client.post("/api/auth/login", json=payload)
    assert resp.status_code == 200
    return resp.json()["data"]


def test_pending_list_confirm_then_unblock():
    data = _login("13800009888", diseases=["diabetes"])
    headers = {"Authorization": f"Bearer {data['token']}"}

    plan = client.post("/api/plans/generate", headers=headers).json()["data"]
    assert plan["confirmation"] == "PENDING"

    pending = client.get("/api/plans/pending").json()["data"]
    assert any(p["id"] == plan["id"] for p in pending)

    # 严格阻塞：任务区与评估均不可用
    blocked = client.post("/api/tasks/generate", headers=headers).json()["data"]
    assert blocked["blocked"] is True
    assert blocked["reason"] == "PLAN_PENDING_CONFIRMATION"
    assert blocked["planId"] == plan["id"]

    assessed = client.post("/api/assess/evaluate", headers=headers).json()
    assert assessed["code"] == 4090
    assert assessed["data"]["reason"] == "PLAN_PENDING_CONFIRMATION"

    # 人工确认 → 解除阻塞
    confirmed = client.post(
        f"/api/plans/{plan['id']}/confirm",
        json={"decision": "CONFIRMED", "reviewer": "医护C"},
    ).json()["data"]
    assert confirmed["status"] == "ACTIVE"

    tasks = client.post("/api/tasks/generate", headers=headers).json()["data"]["tasks"]
    assert len(tasks) == 6


def test_confirm_reject_via_api_regenerates_and_archives_old():
    data = _login("13800009877")
    headers = {"Authorization": f"Bearer {data['token']}"}
    plan = client.post("/api/plans/generate", headers=headers).json()["data"]

    resp = client.post(
        f"/api/plans/{plan['id']}/confirm",
        json={"decision": "REJECTED", "comment": "请补充运动计划"},
    ).json()
    assert resp["code"] == 0
    new = resp["data"]
    assert new["id"] != plan["id"]
    assert new["confirmation"] == "PENDING"
    assert new["rejectedPlanId"] == plan["id"]

    old = client.get(f"/api/plans/{plan['id']}", headers=headers).json()["data"]
    assert old["status"] == "ARCHIVED"
    assert old["confirmation"] == "REJECTED"


def test_internal_key_enforced(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", "secret-123")
    get_settings.cache_clear()
    try:
        assert client.get("/api/plans/pending").status_code == 403
        assert (
            client.get("/api/plans/pending", headers={"X-Internal-Key": "secret-123"}).status_code
            == 200
        )
    finally:
        get_settings.cache_clear()

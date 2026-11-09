"""PlanService：JSON 解析入库 / 过期判定 / 生成与幂等。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.adapters.llm.mock import plan_content as mock_plan_content
from app.adapters.ooh.provider import MockOohProvider
from app.config import get_settings
from app.models.patient import Patient
from app.models.plan import HealthPlan
from app.schemas.plan_content import HealthPlanContent
from app.services.plan_service import PlanCancelledError, PlanService, parse_content


class _StubLlm:
    """返回确定性计划 JSON 的 LLM 桩。"""

    def __init__(self, content: dict | None = None):
        self.content = content or mock_plan_content()
        self.calls = 0
        self.feedbacks: list[list[str] | None] = []

    def generate_plan(
        self,
        patient_context: dict,
        feedback: list[str] | None = None,
        on_retry=None,
    ) -> dict:
        self.calls += 1
        self.feedbacks.append(feedback)
        return self.content


class _FlakyProvider(MockOohProvider):
    def __init__(self):
        self.device_calls = 0

    def get_device_data(self, patient_id: int) -> list[dict]:
        self.device_calls += 1
        if self.device_calls == 1:
            raise RuntimeError("device api timeout")
        return super().get_device_data(patient_id)


def _make_patient(db, ooh_id: int = 1001) -> Patient:
    patient = Patient(ooh_patient_id=ooh_id, phone=f"138{ooh_id:08d}", name="张三")
    db.add(patient)
    db.commit()
    db.refresh(patient)
    return patient


def test_parse_content_splits_template():
    """模板 JSON 应被正确拆解为主表字段与各子表数据。"""
    content = HealthPlanContent.model_validate(mock_plan_content()).model_dump()
    parsed = parse_content(content)

    assert parsed.status == "DRAFT"
    assert parsed.confirmation == "PENDING"
    assert parsed.title == "健康管理计划核心模板"
    # 4 个基线指标：空腹血糖 / 糖化 / 血压 / BMI
    assert {m["code"] for m in parsed.baseline_metrics} == {
        "GLU_FASTING",
        "HBAC1C",
        "BP",
        "BMI",
    }
    assert len(parsed.diagnoses) == 2
    assert len(parsed.lifestyles) == 3
    # 3 + 3 + 3 + 3 = 12 个目标
    assert len(parsed.goals) == 12
    assert sum(len(g["targets"]) for g in parsed.goals) == 9
    assert parsed.goals[0]["phase"] == "SHORT_TERM"
    assert parsed.goals[1]["type"] == "MEASURABLE"
    assert len(parsed.nutrition_rules) == 3
    assert len(parsed.exercises) == 1
    assert len(parsed.predictive_interventions) == 2
    assert parsed.risk_identification and parsed.disease_intervention
    assert parsed.tracking_adjustment is not None


def test_parse_reference_range_in_metrics():
    content = HealthPlanContent.model_validate(mock_plan_content()).model_dump()
    parsed = parse_content(content)
    by_code = {m["code"]: m for m in parsed.baseline_metrics}
    assert by_code["GLU_FASTING"]["reference_low"] == "3.9"
    assert by_code["GLU_FASTING"]["reference_up"] == "6.1"
    assert by_code["HBAC1C"]["reference_low"] is None
    assert by_code["HBAC1C"]["reference_up"] == "6.5"


def test_generate_persists_main_and_child_tables(db):
    patient = _make_patient(db)
    service = PlanService(db, _StubLlm(), MockOohProvider())

    plan = service.generate(patient.id)

    assert plan.id is not None
    assert plan.status == "DRAFT"
    assert plan.confirmation == "PENDING"
    # LOOP 校验追溯落库（Mock 计划一次即通过）
    assert plan.validation_log == [{"attempt": 1, "issues": []}]
    assert plan.ooh_plan_id == 900000 + patient.ooh_patient_id
    assert plan.valid_to is not None
    # 子表数量
    assert len(plan.baseline_metrics) == 4
    assert len(plan.diagnoses) == 2
    assert len(plan.lifestyles) == 3
    assert len(plan.goals) == 12
    assert len(plan.nutrition_rules) == 3
    assert len(plan.exercises) == 1
    assert len(plan.predictive_interventions) == 2
    assert sum(len(g.targets) for g in plan.goals) == 9
    assert plan.plan_content is not None
    assert [entry["stage"] for entry in plan.stage_log] == [
        "patient_data",
        "patient_summary",
        "rag",
        "plan_generation",
        "ooh_sync",
    ]
    assert all(entry["status"] == "passed" for entry in plan.stage_log)


def test_is_expired_rules(db):
    patient = _make_patient(db)
    plan = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        valid_to=datetime.now(timezone.utc) - timedelta(days=1),
    )
    assert PlanService.is_expired(plan) is True

    plan.valid_to = datetime.now(timezone.utc) + timedelta(days=1)
    assert PlanService.is_expired(plan) is False

    plan.status = "ARCHIVED"
    assert PlanService.is_expired(plan) is True


def test_get_valid_plan_returns_none_when_expired(db):
    patient = _make_patient(db)
    plan = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        status="ACTIVE",
        valid_to=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(plan)
    db.commit()

    service = PlanService(db, _StubLlm(), MockOohProvider())
    assert service.get_valid_plan(patient.id) is None


def test_get_or_generate_is_idempotent(db):
    """已有有效计划时不再触发生成。"""
    patient = _make_patient(db)
    llm = _StubLlm()
    service = PlanService(db, llm, MockOohProvider())

    first = service.get_or_generate(patient.id)
    second = service.get_or_generate(patient.id)

    assert first.id == second.id
    assert llm.calls == 1


def test_generate_when_no_valid_plan(db):
    """无有效计划时触发一次生成。"""
    patient = _make_patient(db)
    llm = _StubLlm()
    service = PlanService(db, llm, MockOohProvider())

    assert service.get_valid_plan(patient.id) is None
    plan = service.get_or_generate(patient.id)
    assert plan.id is not None
    assert llm.calls == 1


def test_ooh_sync_failure_does_not_block(db):
    """OOH 同步失败不影响本地计划可用。"""

    class _FailingProvider(MockOohProvider):
        def save_plan(self, patient_id: int, plan_content: dict):
            raise RuntimeError("ooh down")

    patient = _make_patient(db)
    service = PlanService(db, _StubLlm(), _FailingProvider())

    plan = service.generate(patient.id)
    assert plan.id is not None
    assert plan.ooh_plan_id is None
    assert plan.stage_log[-1]["stage"] == "ooh_sync"
    assert plan.stage_log[-1]["status"] == "failed"


def test_patient_data_stage_retries_then_recovers(db):
    patient = _make_patient(db, ooh_id=1101)
    provider = _FlakyProvider()
    service = PlanService(db, _StubLlm(), provider)

    plan = service.generate(patient.id)

    entries = [e for e in plan.stage_log if e["stage"] == "patient_data"]
    assert provider.device_calls == 2
    assert len(entries) == 2
    assert entries[0]["status"] == "failed"
    assert "device api timeout" in entries[0]["issues"][0]
    assert entries[1]["status"] == "passed"


class _FailAfterFirstLlm:
    """首轮返回缺风险识别的计划（触发校验失败），次轮模拟大模型不可用。"""

    def __init__(self):
        self.content = mock_plan_content()
        self.content["basicHealthAssessment"]["riskIdentification"] = []
        self.calls = 0

    def generate_plan(
        self,
        patient_context: dict,
        feedback: list[str] | None = None,
        on_retry=None,
    ) -> dict:
        self.calls += 1
        if self.calls > 1:
            raise RuntimeError("大模型不可用")
        return self.content


class _RetryAwareLlm:
    """生成前先通过 on_retry 回报一次重连，再返回可用计划。"""

    def __init__(self):
        self.calls = 0

    def generate_plan(
        self,
        patient_context: dict,
        feedback: list[str] | None = None,
        on_retry=None,
    ) -> dict:
        self.calls += 1
        if on_retry is not None:
            on_retry(
                {
                    "path": "/chat",
                    "attempt": 1,
                    "maxRetries": 3,
                    "delaySeconds": 2.0,
                    "errorType": "ReadTimeout",
                    "error": "timed out",
                }
            )
        return mock_plan_content()


def test_schema_nonconforming_output_loops_then_raises(db):
    """结构不符 Schema（数值字段被填成文本）：纳入 LOOP 回灌重生成，达上限报错且不落库。"""
    bad = mock_plan_content()
    bad["goalSettingSMART"]["midShortTerm"]["goals"][0]["targets"][0]["value"] = "成形"

    patient = _make_patient(db, ooh_id=1301)
    llm = _StubLlm(bad)
    service = PlanService(db, llm, MockOohProvider())

    with pytest.raises(RuntimeError, match="校验未通过"):
        service.generate(patient.id)

    assert llm.calls == get_settings().plan_max_revisions
    # 结构问题应作为回灌清单传给后续重生成
    assert all(fb and fb[0] == "计划结构不符合 Schema" for fb in llm.feedbacks[1:])
    rows = (
        db.execute(select(HealthPlan).where(HealthPlan.patient_id == patient.id))
        .scalars()
        .all()
    )
    assert rows == []


def test_generation_raises_and_persists_nothing_on_llm_failure(db):
    """中途大模型失败：直接抛错且不落库，不做断点续跑/兜底落库。"""
    patient = _make_patient(db, ooh_id=1201)
    llm = _FailAfterFirstLlm()
    service = PlanService(db, llm, MockOohProvider())

    with pytest.raises(RuntimeError, match="大模型不可用"):
        service.generate(patient.id)

    assert llm.calls == 2
    rows = (
        db.execute(select(HealthPlan).where(HealthPlan.patient_id == patient.id))
        .scalars()
        .all()
    )
    assert rows == []


def test_generation_emits_retry_progress_while_waiting_for_llm(db):
    """第 4 步重试时，应先推送 running 进度，再在成功后落 passed。"""
    patient = _make_patient(db, ooh_id=1203)
    stage_events: list[dict] = []
    service = PlanService(
        db,
        _RetryAwareLlm(),
        MockOohProvider(),
        on_stage=lambda entry: stage_events.append(entry),
    )

    plan = service.generate(patient.id)

    llm_events = [e for e in stage_events if e["stage"] == "plan_generation"]
    assert plan.id is not None
    assert any(e["status"] == "running" for e in llm_events)
    assert any("正在重连" in "；".join(e["issues"]) for e in llm_events if e["status"] == "running")
    assert llm_events[-1]["status"] == "passed"


def test_generation_aborts_without_persisting_when_cancelled(db):
    """前台断开后（should_cancel 为真）：抛取消异常且不落库，避免偷偷多出一份计划。"""
    patient = _make_patient(db, ooh_id=1204)
    stub = _StubLlm()
    service = PlanService(
        db,
        stub,
        MockOohProvider(),
        should_cancel=lambda: True,
    )

    with pytest.raises(PlanCancelledError):
        service.generate(patient.id)

    rows = (
        db.execute(select(HealthPlan).where(HealthPlan.patient_id == patient.id))
        .scalars()
        .all()
    )
    assert rows == []
    assert stub.calls == 0  # 取消发生在调用大模型之前


def test_regenerate_keeps_old_plan_visible_until_new_one_lands(db):
    """重新生成期间旧版不被提前归档；新版落库后才归档旧版。"""
    patient = _make_patient(db, ooh_id=1205)
    service = PlanService(db, _StubLlm(), MockOohProvider())
    old = service.generate(patient.id)

    seen: list[str] = []
    inner = service.generate

    def spy(*args, **kwargs):
        # 生成过程中旧版仍是有效计划（未被提前归档）
        seen.append(service.get_valid_plan(patient.id).status)
        return inner(*args, **kwargs)

    service.generate = spy  # type: ignore[method-assign]
    new = service.regenerate(patient.id)

    assert seen == ["DRAFT"]
    assert new.id != old.id
    assert db.get(HealthPlan, old.id).status == "ARCHIVED"
    assert db.get(HealthPlan, old.id).confirmation == "REJECTED"


def test_generation_raises_when_no_attempt_succeeds(db):
    """全部轮次 LLM 均失败且无可用成果：明确报错，不静默产出假数据。"""

    class _AlwaysFailLlm:
        def generate_plan(
            self,
            patient_context: dict,
            feedback: list[str] | None = None,
            on_retry=None,
        ) -> dict:
            raise RuntimeError("大模型不可用")

    patient = _make_patient(db, ooh_id=1202)
    service = PlanService(db, _AlwaysFailLlm(), MockOohProvider())

    with pytest.raises(RuntimeError, match="大模型不可用"):
        service.generate(patient.id)


def test_generate_rejects_empty_skeleton_without_persisting(db):
    """上游只返回「区块壳全在、内容全空」的退化骨架：不得落库、不得同步 OOH。"""
    skeleton = {
        "planMeta": {"title": "", "status": "", "confirmation": "", "version": ""},
        "basicHealthAssessment": {"baselineMetrics": {}, "diagnoses": [],
                                  "lifestyleInventory": [], "riskIdentification": []},
        "goalSettingSMART": {},
        "coreExecutionPlan": {},
        "trackingAndAdjustment": {},
    }
    saved: list[int] = []

    class _RecordingProvider(MockOohProvider):
        def save_plan(self, patient_id: int, plan_content: dict):
            saved.append(patient_id)
            return super().save_plan(patient_id, plan_content)

    patient = _make_patient(db, ooh_id=1206)
    stub = _StubLlm(skeleton)
    service = PlanService(db, stub, _RecordingProvider())

    with pytest.raises(RuntimeError, match="生成失败|空骨架"):
        service.generate(patient.id)

    rows = (
        db.execute(select(HealthPlan).where(HealthPlan.patient_id == patient.id))
        .scalars()
        .all()
    )
    assert rows == []
    assert saved == []
    assert stub.calls >= 1

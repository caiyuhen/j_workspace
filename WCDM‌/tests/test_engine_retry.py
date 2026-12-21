from pathlib import Path
from types import SimpleNamespace

import pytest

from app.adapters.ooh.client import OOHError
from app.agent.engine import AgentEngine
from app.agent.hooks.audit import AuditHook
from app.agent.hooks.base import HookResult


class FakeOOH:
    def __init__(self, snapshot):
        self.snapshot = snapshot

    def fetch_patient_snapshot(self, _patient_id):
        return self.snapshot


class FakeLLM:
    def __init__(self, structured_responses=None, task_responses=None):
        self.structured_responses = list(structured_responses or [])
        self.task_responses = list(task_responses or [])
        self.structured_calls = 0
        self.task_calls = []
        self.plan_prompts = []

    def chat_json(self, prompt, session_id=None, **_kwargs):
        if "-struct-" in session_id:
            self.structured_calls += 1
            data = self.structured_responses.pop(0)
        elif "-plan-" in session_id:
            self.plan_prompts.append(prompt)
            data = {"planMeta": {"status": "草稿"}}
        elif "-task-" in session_id:
            self.task_calls.append(prompt)
            if "event" in session_id:
                data = {"tasks": []}
            else:
                data = {"tasks": self.task_responses.pop(0)}
        else:
            raise AssertionError(session_id)
        return {"data": data, "raw": {"rag_meta": {}}}

    def upload_material(self, _path):
        raise RuntimeError("upload disabled in test")


def _snapshot():
    return {
        "patientId": 1,
        "diagnosisData": [
            {
                "menuList": [
                    {
                        "menuName": "个人信息",
                        "fieldList": [
                            {"code": "NAME", "value": "张三"},
                            {"code": "PHONE", "value": "13800000000"},
                        ],
                    }
                ]
            }
        ],
        "deviceData": [],
    }


def _valid_structured():
    return {
        "patientId": 1,
        "identity": {},
        "diagnoses": [],
        "baselineMetrics": [],
        "dataGaps": [],
    }


def _daily(offset=0):
    return {
        "taskType": "DAILY",
        "category": "其他",
        "title": "普通任务",
        "dayOffset": offset,
    }


def _engine(monkeypatch, tmp_path, llm, task_results=None):
    engine = AgentEngine(ooh=FakeOOH(_snapshot()), llm=llm)
    monkeypatch.setattr(engine, "_load_prior_scales", lambda _pid: [])
    monkeypatch.setattr(
        engine, "_dump_json", lambda *_args, **_kwargs: tmp_path / "out.json"
    )
    monkeypatch.setattr(
        engine, "_dump_markdown", lambda *_args, **_kwargs: tmp_path / "out.md"
    )
    plan_contexts = []

    def plan_run(_payload, context):
        plan_contexts.append(context)
        return HookResult.ok()

    engine.plan_hook = SimpleNamespace(run=plan_run)
    results = list(task_results or [HookResult.ok(data={"applicable_dimensions": []})])

    def task_run(_payload, _context):
        return results.pop(0)

    engine.task_hook = SimpleNamespace(run=task_run)
    return engine, plan_contexts


def test_engine_passes_raw_snapshot_to_plan_fact_validation(monkeypatch, tmp_path):
    llm = FakeLLM(structured_responses=[_valid_structured()], task_responses=[[_daily()]])
    engine, plan_contexts = _engine(monkeypatch, tmp_path, llm)
    result = engine.run(1, trace_id="trace-fixed-by-run")
    assert result.trace_id == "trace-fixed-by-run"
    assert plan_contexts
    assert plan_contexts[0]["snapshot"]["patientId"] == 1
    assert isinstance(plan_contexts[0]["facts"], list)
    assert result.fetch_status == {}


def test_plan_retry_keeps_frozen_profile_and_prior_scales(monkeypatch, tmp_path):
    structured = _valid_structured()
    structured["dataGaps"] = ["设备数据拉取失败，不能视为无测量"]
    llm = FakeLLM(structured_responses=[structured], task_responses=[[_daily()]])
    engine, _ = _engine(monkeypatch, tmp_path, llm)
    snapshot = _snapshot()
    snapshot["deviceData"] = [{
        "code": "GLU", "value": 7.2, "unit": "mmol/L",
        "measuredAt": "2026-12-15T08:00:00",
    }]
    engine.ooh = FakeOOH(snapshot)
    engine._load_prior_scales = lambda _pid: [{
        "scaleCode": "PHQ9", "level": "中度", "totalScore": 12,
    }]
    results = iter([
        HookResult.fail(
            ["短期目标缺少可衡量指标"],
            "请补齐短期目标的可衡量指标",
        ),
        HookResult.ok(),
    ])
    engine.plan_hook = SimpleNamespace(run=lambda *_args: next(results))

    engine.run(1)

    assert len(llm.plan_prompts) == 2
    retry_prompt = llm.plan_prompts[1]
    assert "冻结的患者结构化画像" in retry_prompt
    assert "设备数据拉取失败，不能视为无测量" in retry_prompt
    assert "原始实测事实索引" in retry_prompt
    assert "GLU" in retry_prompt and "7.2" in retry_prompt
    assert "PHQ9" in retry_prompt
    assert "请补齐短期目标的可衡量指标" in retry_prompt


def test_diagnosis_fetch_error_raises_ooh_before_llm(monkeypatch, tmp_path):
    llm = FakeLLM()
    engine, _ = _engine(monkeypatch, tmp_path, llm)
    snapshot = _snapshot()
    snapshot["fetchStatus"] = {"diagnosisData": "error"}
    engine.ooh = FakeOOH(snapshot)

    with pytest.raises(OOHError, match="诊次数据拉取失败"):
        engine.run(1)
    assert llm.structured_calls == 0


def test_structured_output_is_validated_and_retried(monkeypatch, tmp_path):
    valid = {
        "patientId": 1,
        "identity": {},
        "diagnoses": [],
        "baselineMetrics": [],
        "dataGaps": [],
    }
    llm = FakeLLM(structured_responses=[{}, valid], task_responses=[[_daily()]])
    engine, _ = _engine(monkeypatch, tmp_path, llm)
    result = engine.run(1)
    assert llm.structured_calls == 2
    assert result.structured == valid


def test_identity_context_includes_local_patient_expectations(monkeypatch, tmp_path):
    engine, _ = _engine(monkeypatch, tmp_path, FakeLLM())
    captured = {}

    def reject_identity(_snapshot, context):
        captured.update(context)
        return SimpleNamespace(passed=False, issues=["stop"], feedback="stop")

    monkeypatch.setattr(engine, "identity_hook", SimpleNamespace(run=reject_identity))
    monkeypatch.setattr(
        engine,
        "_load_identity_expectations",
        lambda _patient_id: {"expected_name": "张三", "expected_phone": "13800138000"},
        raising=False,
    )

    with pytest.raises(RuntimeError, match="身份守卫拦截"):
        engine.run(1001)

    assert captured["expected_name"] == "张三"
    assert captured["expected_phone"] == "13800138000"
    assert captured["patient_id"] == 1001


def test_task_validation_feedback_retry_uses_corrected_tasks(monkeypatch, tmp_path):
    corrected = [_daily()]
    llm = FakeLLM(structured_responses=[_valid_structured()], task_responses=[corrected])
    failed = HookResult.fail(["dayOffset 非法"], "请修正 dayOffset")
    engine, _ = _engine(
        monkeypatch,
        tmp_path,
        llm,
        task_results=[failed, HookResult.ok(data={"applicable_dimensions": []})],
    )
    result = engine.run(1)
    assert result.tasks == corrected
    assert any("请修正 dayOffset" in prompt for prompt in llm.task_calls)


def test_validation_states_include_attempts_issues_and_run_context(
    monkeypatch, tmp_path, mongo_logs
):
    llm = FakeLLM(
        structured_responses=[{}, _valid_structured()],
        task_responses=[[_daily()]],
    )
    engine, _ = _engine(
        monkeypatch,
        tmp_path,
        llm,
        task_results=[
            HookResult.fail(["dayOffset 非法"], "请修正 dayOffset"),
            HookResult.ok(data={"applicable_dimensions": []}),
        ],
    )
    plan_results = iter([
        HookResult.fail(["目标不可衡量"], "请补齐衡量指标"),
        HookResult.ok(),
    ])
    engine.plan_hook = SimpleNamespace(run=lambda *_args: next(plan_results))
    engine.audit = AuditHook(
        None, "trace-engine-context", patient_id=88, run_id=99, plan_id=100
    )

    engine.run(1)

    docs = mongo_logs.documents("audit_log")
    for action, attempt in (
        ("structure_validation:fail", 1),
        ("plan_validation:fail", 1),
        ("task_validation:fail", 1),
    ):
        doc = next(item for item in docs if item["action"] == action)
        assert doc["run_id"] == 99
        assert doc["patient_id"] == 88
        assert doc["plan_id"] == 100
        assert doc["payload"]["attempt"] == attempt
        assert doc["payload"]["issues"]
    assert any(doc["action"] == "plan_validation:pass" for doc in docs)
    assert any(doc["action"] == "task_validation:pass" for doc in docs)

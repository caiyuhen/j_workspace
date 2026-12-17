from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import agent_service, plan_service


def _plan_content() -> dict:
    return {
        "planMeta": {"title": "运行可靠性测试计划"},
        "basicHealthAssessment": {"baselineMetrics": {}, "diagnoses": []},
        "goalSettingSMART": {},
        "coreExecutionPlan": {},
    }


class _FakeOOH:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.calls = []

    def save_plan(self, patient_id, content):
        self.calls.append((patient_id, content))
        if self.fail:
            raise RuntimeError("temporary upstream failure")
        return 910000 + len(self.calls)


def _engine_result(trace_id: str = "trace-run-test"):
    return SimpleNamespace(
        trace_id=trace_id,
        patient_id=991800000,
        identity={"NAME": "运行可靠性患者", "PHONE": "13800138000"},
        structured={"diagnoses": [], "highRiskDiseases": []},
        plan=_plan_content(),
        tasks=[],
        measured_baseline_codes=[],
        loop_log=[],
        rag_meta={},
        measured_facts=[],
        fetch_status={"deviceData": "ok"},
        fetch_errors={},
        structured_file=None,
        attachment_file=None,
        plan_file=None,
        task_file=None,
    )


class _FakeEngine:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def run(self, patient_id, progress=None, trace_id=None):
        self.calls += 1
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        if trace_id:
            result.trace_id = trace_id
        return result


def test_ooh_failure_leaves_backoff_outbox_and_retry_succeeds(db, patient):
    from app.db.models import OohOutboxEvent
    from app.services.ooh_outbox_service import retry_pending_outbox

    ooh = _FakeOOH(fail=True)
    plan = plan_service.save_plan(
        db,
        patient.id,
        patient.ooh_patient_id,
        _plan_content(),
        trace_id="trace-outbox-retry",
        ooh=ooh,
    )

    event = db.query(OohOutboxEvent).filter(OohOutboxEvent.plan_id == plan.id).one()
    assert event.status == "PENDING"
    assert event.attempts == 1
    assert event.next_attempt_at is not None

    ooh.fail = False
    summary = retry_pending_outbox(db, ooh=ooh, force=True)
    db.refresh(event)

    assert summary["success"] == 1
    assert event.status == "SUCCESS"
    assert event.attempts == 2
    assert plan.ooh_plan_id == 910002


def test_outbox_retry_backfills_goal_codes_for_legacy_payload(db, plan):
    from app.db.models import OohOutboxEvent
    from app.services.ooh_outbox_service import retry_pending_outbox

    payload = {
        "planMeta": {"status": "DRAFT"},
        "goalSettingSMART": {
            "shortTerm": {
                "phase": "短期",
                "goals": [
                    {
                        "type": "行为目标",
                        "category": "饮食",
                        "description": "历史消息缺少目标编码",
                        "targets": [],
                    }
                ],
            }
        },
    }
    event = OohOutboxEvent(
        plan_id=plan.id,
        ooh_patient_id=plan.ooh_patient_id,
        operation="PLAN_SAVE",
        payload=payload,
        status="PENDING",
        attempts=1,
        max_attempts=8,
    )
    db.add(event)
    db.flush()

    ooh = _FakeOOH()

    summary = retry_pending_outbox(db, ooh=ooh, force=True)

    assert summary["success"] == 1
    assert len(ooh.calls) == 1
    sent_content = ooh.calls[0][1]
    goal = sent_content["goalSettingSMART"]["shortTerm"]["goals"][0]
    assert goal["goalCode"] == "G1"


def test_pipeline_reuses_engine_result_after_business_stage_failure(db, monkeypatch):
    from app.db.models import AgentRun, HealthPlan, OOHMeasuredFact

    engine_result = _engine_result("trace-engine-reuse")

    engine_result.measured_facts = [
        {
            "factKey": "fact-reuse-1",
            "code": "GLU_FASTING",
            "normCode": "GLU_FASTING",
            "value": 7.2,
            "unit": "mmol/L",
            "measuredAt": "2026-12-15T08:00:00",
            "sourcePath": "deviceData[0].value",
        }
    ]

    fake = _FakeEngine([engine_result])
    monkeypatch.setattr(agent_service, "AgentEngine", lambda **kwargs: fake)
    monkeypatch.setattr(
        agent_service.scale_service, "bind_scales_for_plan", lambda *a, **k: []
    )

    real_save_plan = plan_service.save_plan
    save_calls = []

    def _fail_first_save(*args, **kwargs):
        save_calls.append(1)
        if len(save_calls) == 1:
            raise RuntimeError("business stage temporarily failed")
        return real_save_plan(*args, **kwargs)

    monkeypatch.setattr(agent_service.plan_service, "save_plan", _fail_first_save)
    ooh_patient_id = 991800003

    with pytest.raises(RuntimeError, match="business stage temporarily failed"):
        agent_service.run_full_pipeline(
            db, ooh_patient_id, ooh=_FakeOOH(), llm=object(),
            idempotency_key="generate-key-engine-reuse",
        )

    run = db.query(AgentRun).filter(
        AgentRun.idempotency_key == "generate-key-engine-reuse"
    ).one()
    assert run.engine_result is not None
    assert run.status == "FAILED"
    assert db.query(OOHMeasuredFact).filter(
        OOHMeasuredFact.trace_id == run.trace_id
    ).count() == 1

    result = agent_service.run_full_pipeline(
        db, ooh_patient_id, ooh=_FakeOOH(), llm=object(),
        idempotency_key="generate-key-engine-reuse",
    )

    db.refresh(run)
    assert fake.calls == 1
    assert len(save_calls) == 2
    assert result["plan_id"] == run.plan_id
    assert run.status == "SUCCESS"
    assert run.attempt == 2
    assert db.query(HealthPlan).filter(
        HealthPlan.ooh_patient_id == ooh_patient_id
    ).count() == 1
    assert db.query(OOHMeasuredFact).filter(
        OOHMeasuredFact.trace_id == run.trace_id
    ).count() == 1


def test_pipeline_same_idempotency_key_replays_success_without_duplicates(
    db, monkeypatch
):
    from app.db.models import AgentRun, HealthPlan, Message

    fake = _FakeEngine([_engine_result()])
    monkeypatch.setattr(agent_service, "AgentEngine", lambda **kwargs: fake)
    monkeypatch.setattr(
        agent_service.scale_service, "bind_scales_for_plan", lambda *a, **k: []
    )
    ooh = _FakeOOH()

    first = agent_service.run_full_pipeline(
        db, 991800001, ooh=ooh, llm=object(), idempotency_key="generate-key-1"
    )
    second = agent_service.run_full_pipeline(
        db, 991800001, ooh=ooh, llm=object(), idempotency_key="generate-key-1"
    )

    assert second["plan_id"] == first["plan_id"]
    assert second.get("idempotent_replay") is True
    assert fake.calls == 1
    assert db.query(HealthPlan).filter(HealthPlan.id == first["plan_id"]).count() == 1
    assert db.query(Message).filter(Message.tool_calls["trace_id"].astext == first["trace_id"]).count() == 1
    run = db.query(AgentRun).filter(AgentRun.idempotency_key == "generate-key-1").one()
    assert run.status == "SUCCESS"
    assert run.plan_id == first["plan_id"]


def test_pipeline_failure_is_recorded_and_same_key_can_retry(db, monkeypatch):
    from app.db.models import AgentRun, AgentRunEvent

    fake = _FakeEngine([RuntimeError("llm unavailable"), _engine_result("trace-retry-key")])
    monkeypatch.setattr(agent_service, "AgentEngine", lambda **kwargs: fake)
    monkeypatch.setattr(
        agent_service.scale_service, "bind_scales_for_plan", lambda *a, **k: []
    )

    with pytest.raises(RuntimeError, match="llm unavailable"):
        agent_service.run_full_pipeline(
            db, 991800002, ooh=_FakeOOH(), llm=object(),
            idempotency_key="generate-key-2",
        )

    run = db.query(AgentRun).filter(AgentRun.idempotency_key == "generate-key-2").one()
    assert run.status == "FAILED"
    assert run.stage == "engine"
    assert db.query(AgentRunEvent).filter(
        AgentRunEvent.run_id == run.id,
        AgentRunEvent.stage == "engine",
        AgentRunEvent.status == "FAILED",
    ).count() == 1

    result = agent_service.run_full_pipeline(
        db, 991800002, ooh=_FakeOOH(), llm=object(),
        idempotency_key="generate-key-2",
    )
    db.refresh(run)

    assert result["plan_id"] == run.plan_id
    assert run.status == "SUCCESS"
    assert run.attempt == 2
    assert fake.calls == 2


def test_concurrent_same_idempotency_key_creates_one_run_and_one_active_worker():
    import uuid
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db.connection import SessionLocal
    from app.db.models import AgentRun, AgentRunEvent
    from app.services.agent_run_service import AgentRunAlreadyRunning, begin_run

    ooh_patient_id = 991800000 + (uuid.uuid4().int % 100000)
    key = f"concurrent-{uuid.uuid4().hex}"
    barrier = Barrier(2)

    def _begin():
        session = SessionLocal()
        try:
            barrier.wait(timeout=5)
            run = begin_run(
                session, ooh_patient_id,
                idempotency_key=key, trace_id=uuid.uuid4().hex,
            )
            return "started", run.id
        except AgentRunAlreadyRunning:
            return "already_running", None
        except Exception as exc:  # 返回给主线程断言，避免线程堆栈淹没真正结果
            return type(exc).__name__, str(exc)
        finally:
            session.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: _begin(), range(2)))

        assert sorted(item[0] for item in outcomes) == ["already_running", "started"]
        with SessionLocal() as session:
            assert session.query(AgentRun).filter(
                AgentRun.ooh_patient_id == ooh_patient_id,
                AgentRun.idempotency_key == key,
            ).count() == 1
    finally:
        with SessionLocal() as session:
            runs = session.query(AgentRun).filter(
                AgentRun.ooh_patient_id == ooh_patient_id,
                AgentRun.idempotency_key == key,
            ).all()
            for run in runs:
                session.query(AgentRunEvent).filter(
                    AgentRunEvent.run_id == run.id
                ).delete(synchronize_session=False)
                session.delete(run)
            session.commit()

from app.agent.hooks.audit import AuditHook
from app.db.models import AgentRun, AgentRunEvent, AuditLog
from app.services import agent_run_service


def test_agent_audit_goes_to_mongo_with_run_and_plan_context(db, patient, plan, mongo_logs):
    hook = AuditHook(
        db,
        "trace-audit-1",
        patient_id=patient.id,
        run_id=41,
        plan_id=plan.id,
    )

    hook.record(
        "plan_validation:fail",
        payload={"attempt": 2, "issues": ["missing baseline"]},
        detail="第 2 轮问题",
        hook="plan_validation",
    )

    assert db.query(AuditLog).filter(AuditLog.trace_id == "trace-audit-1").count() == 0
    docs = mongo_logs.documents("audit_log")
    assert len(docs) == 1
    doc = docs[0]
    assert doc["trace_id"] == "trace-audit-1"
    assert doc["patient_id"] == patient.id
    assert doc["run_id"] == 41
    assert doc["plan_id"] == plan.id
    assert doc["hook"] == "plan_validation"
    assert doc["action"] == "plan_validation:fail"
    assert doc["payload"]["attempt"] == 2


def test_run_stage_event_updates_business_run_but_not_pg_event(db, patient, plan, mongo_logs):
    run = AgentRun(
        trace_id="trace-run-event-1",
        ooh_patient_id=800000001,
        patient_id=patient.id,
        plan_id=plan.id,
        trigger="API",
        status="RUNNING",
        attempt=2,
    )
    db.add(run)
    db.commit()

    agent_run_service.record_event(db, run, "engine", "SUCCESS", duration_ms=12.5)

    assert run.stage == "engine"
    assert db.query(AgentRunEvent).filter(AgentRunEvent.run_id == run.id).count() == 0
    docs = mongo_logs.documents("agent_run_event")
    assert len(docs) == 1
    doc = docs[0]
    assert doc["run_id"] == run.id
    assert doc["trace_id"] == run.trace_id
    assert doc["patient_id"] == patient.id
    assert doc["plan_id"] == plan.id
    assert doc["attempt"] == 2
    assert doc["stage"] == "engine"
    assert doc["status"] == "SUCCESS"
    assert doc["duration_ms"] == 12.5

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db import models as m
from app.services import mongo_log_service as mongo_logs

_ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


agent_metrics = _load_script("agent_run_metrics_log_read_test", "agent_run_metrics.py")
export_snapshot = _load_script("export_full_snapshot_log_read_test", "export_full_snapshot.py")

_START = datetime(2098, 1, 1, tzinfo=timezone.utc)
_END = datetime(2098, 2, 1, tzinfo=timezone.utc)


def _mongo_audit(
    *,
    doc_id: int,
    event_id: str,
    action: str,
    created_at: datetime,
    patient_id: int | None,
    payload: dict | None = None,
) -> dict:
    return {
        "id": doc_id,
        "event_id": event_id,
        "patient_id": patient_id,
        "trace_id": f"trace-{doc_id}",
        "hook": "auto_refresh",
        "action": action,
        "payload": payload or {},
        "detail": None,
        "created_at": created_at,
        "updated_at": created_at,
        "_id": f"mongo-object-{doc_id}",
    }


def test_metrics_merge_pg_and_mongo_events_and_associate_only_pg_runs(db):
    run = m.AgentRun(
        trace_id="trace-metrics-mongo-1",
        ooh_patient_id=991000001,
        trigger="API",
        status="SUCCESS",
        started_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
        finished_at=datetime(2098, 1, 2, 0, 1, tzinfo=timezone.utc),
    )
    db.add(run)
    db.flush()
    pg_event = m.AgentRunEvent(
        run_id=run.id,
        stage="engine",
        attempt=1,
        status="SUCCESS",
        duration_ms=10,
        created_at=datetime(2098, 1, 2, 0, 2, tzinfo=timezone.utc),
    )
    db.add(pg_event)
    db.flush()

    mongo_logs.get_writer().enqueue("agent_run_event", {
        "id": pg_event.id,
        "event_id": f"pg:agent_run_event:{pg_event.id}",
        "run_id": run.id,
        "stage": "engine",
        "attempt": 1,
        "status": "SUCCESS",
        "duration_ms": 10,
        "created_at": pg_event.created_at,
    })
    mongo_logs.get_writer().enqueue("agent_run_event", {
        "id": 991001,
        "event_id": "agent-event-new-1",
        "run_id": run.id,
        "stage": "engine",
        "attempt": 2,
        "status": "FAILED",
        "duration_ms": 30,
        "created_at": datetime(2098, 1, 3, tzinfo=timezone.utc),
    })
    mongo_logs.get_writer().enqueue("agent_run_event", {
        "id": 991002,
        "event_id": "agent-event-other-run",
        "run_id": run.id + 999_999,
        "stage": "engine",
        "attempt": 1,
        "status": "SUCCESS",
        "duration_ms": 999,
        "created_at": datetime(2098, 1, 3, tzinfo=timezone.utc),
    })
    mongo_logs.get_writer().enqueue("audit_log", _mongo_audit(
        doc_id=991003,
        event_id="audit-skip-new-1",
        action="REFRESH_SKIPPED",
        created_at=datetime(2098, 1, 4, tzinfo=timezone.utc),
        patient_id=None,
        payload={"trigger": "MANUAL", "reason": "failure_cooldown"},
    ))
    mongo_logs.get_writer().enqueue("audit_log", _mongo_audit(
        doc_id=991004,
        event_id="audit-wrong-action",
        action="REFRESH_COMPLETED",
        created_at=datetime(2098, 1, 4, tzinfo=timezone.utc),
        patient_id=None,
        payload={"trigger": "MANUAL", "reason": "must_not_count"},
    ))

    result = agent_metrics.collect_metrics(db, since=_START, until=_END)

    stage = next(
        row for row in result["stages_by_trigger_and_name"]
        if row["trigger"] == "API" and row["stage"] == "engine"
    )
    assert stage == {
        "trigger": "API",
        "stage": "engine",
        "events": 2,
        "succeeded": 1,
        "failed": 1,
        "events_after_retry": 1,
        "p50_ms": 20.0,
        "p95_ms": 29.0,
        "kind": "request",
    }
    assert result["refresh_skips"] == [
        {"trigger": "MANUAL", "reason": "failure_cooldown", "count": 1}
    ]
    assert result["refresh_skip_total"] == 1
    assert result["window"]["refresh_skips_time_field"] == "audit_log.created_at"
    json.dumps(result)


def test_metrics_mongo_read_failure_is_explicit(db, monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("mongo unavailable")

    monkeypatch.setattr(agent_metrics.mongo_logs, "find_documents", _boom)

    with pytest.raises(RuntimeError, match="MongoDB.*(audit_log|agent_run_event)"):
        agent_metrics.collect_metrics(db, since=_START, until=_END)


def _seed_export_audits(db, patient):
    pg_audit = m.AuditLog(
        patient_id=patient.id,
        hook="auto_refresh",
        action="export_test_pg",
        payload={"source": "pg"},
        created_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
    )
    db.add(pg_audit)
    db.flush()
    mongo_logs.get_writer().enqueue("audit_log", _mongo_audit(
        doc_id=pg_audit.id,
        event_id=f"pg:audit_log:{pg_audit.id}",
        action="export_test_pg",
        created_at=pg_audit.created_at,
        patient_id=patient.id,
        payload={"source": "backfill"},
    ))
    mongo_logs.get_writer().enqueue("audit_log", _mongo_audit(
        doc_id=992001,
        event_id="audit-export-new-1",
        action="export_test_mongo",
        created_at=datetime(2098, 1, 1, tzinfo=timezone.utc),
        patient_id=patient.id,
        payload={"source": "mongo"},
    ))
    return pg_audit


def _patient_audit_rows(snapshot, patient_id: int) -> list[dict]:
    patient = next(p for p in snapshot["patients"] if p["id"] == patient_id)
    return patient["audit_logs"]


def _export_test_actions(snapshot, patient_id: int) -> list[dict]:
    return [
        row for row in _patient_audit_rows(snapshot, patient_id)
        if row["action"] in {"export_test_pg", "export_test_mongo"}
    ]


def test_full_snapshot_merges_once_groups_and_sorts_audits(db, patient, monkeypatch):
    _seed_export_audits(db, patient)
    other = m.Patient(ooh_patient_id=992000000 + patient.id, name="other")
    db.add(other)
    db.flush()
    mongo_logs.get_writer().enqueue("audit_log", _mongo_audit(
        doc_id=992002,
        event_id="audit-export-other-patient",
        action="export_test_other",
        created_at=datetime(2098, 1, 3, tzinfo=timezone.utc),
        patient_id=other.id,
    ))
    mongo_logs.get_writer().enqueue("audit_log", _mongo_audit(
        doc_id=992003,
        event_id="audit-export-global",
        action="export_test_global",
        created_at=datetime(2098, 1, 4, tzinfo=timezone.utc),
        patient_id=None,
    ))

    calls: list[str] = []
    original = mongo_logs.find_documents

    def _counting_find(collection, *args, **kwargs):
        calls.append(collection)
        return original(collection, *args, **kwargs)

    monkeypatch.setattr(export_snapshot.mongo_logs, "find_documents", _counting_find)

    snapshot = export_snapshot.build_snapshot(db)

    assert calls == ["audit_log"]
    rows = _export_test_actions(snapshot, patient.id)
    assert [row["action"] for row in rows] == ["export_test_mongo", "export_test_pg"]
    assert len(rows) == 2
    assert set(rows[0]) == {c.name for c in m.AuditLog.__table__.columns}
    other_rows = [
        row for row in _patient_audit_rows(snapshot, other.id)
        if row["action"] == "export_test_other"
    ]
    assert [row["action"] for row in other_rows] == ["export_test_other"]
    global_actions = [row["action"] for row in snapshot["shared"]["global_audit_logs"]]
    assert "export_test_global" in global_actions
    assert snapshot["export_meta"]["counts"]["audit_log"] >= 4
    json.dumps(snapshot, default=str)


def test_patient_snapshot_includes_merged_mongo_audits(db, patient):
    _seed_export_audits(db, patient)

    snapshot = export_snapshot.build_patient_snapshot(db, patient.ooh_patient_id)

    rows = _export_test_actions(snapshot, patient.id)
    assert [row["action"] for row in rows] == ["export_test_mongo", "export_test_pg"]
    assert snapshot["export_meta"]["counts"]["audit_log"] >= 2


def test_snapshot_mongo_failure_warns_and_keeps_pg_history(db, patient, monkeypatch, caplog):
    pg_audit = m.AuditLog(
        patient_id=patient.id,
        hook="auto_refresh",
        action="export_test_pg_fallback",
        payload={},
        created_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
    )
    db.add(pg_audit)
    db.flush()

    def _boom(*args, **kwargs):
        raise RuntimeError("mongo unavailable")

    monkeypatch.setattr(export_snapshot.mongo_logs, "find_documents", _boom)

    with caplog.at_level("WARNING"):
        snapshot = export_snapshot.build_patient_snapshot(db, patient.ooh_patient_id)

    actions = [row["action"] for row in _patient_audit_rows(snapshot, patient.id)]
    assert "export_test_pg_fallback" in actions
    assert "MongoDB" in caplog.text
    assert "PostgreSQL" in caplog.text


def _load_backfill_script():
    path = _ROOT / "scripts" / "backfill_logs_to_mongo.py"
    if not path.is_file():
        pytest.fail("缺少 scripts/backfill_logs_to_mongo.py")
    spec = importlib.util.spec_from_file_location("backfill_logs_to_mongo_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_backfill_three_tables_in_batches_and_second_run_skips_existing(
    db, patient, seeded_scales, mongo_logs
):
    from sqlalchemy import func

    backfill = _load_backfill_script()
    models = {
        "audit_log": m.AuditLog,
        "agent_run_event": m.AgentRunEvent,
        "scale_review_audit": m.ScaleReviewAudit,
    }
    after_ids = {
        collection: db.query(func.max(model.id)).scalar() or 0
        for collection, model in models.items()
    }

    run = m.AgentRun(
        trace_id="trace-backfill-metrics-1",
        ooh_patient_id=993000001,
        patient_id=patient.id,
        trigger="MANUAL",
        status="SUCCESS",
        started_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
    )
    db.add(run)
    for index in range(3):
        db.add(m.AuditLog(
            patient_id=patient.id,
            hook="backfill_test",
            action=f"backfill_audit_{index}",
            payload={"index": index},
            created_at=datetime(2098, 1, 2, tzinfo=timezone.utc) + timedelta(minutes=index),
        ))
    db.flush()
    for index in range(2):
        db.add(m.AgentRunEvent(
            run_id=run.id,
            stage=f"stage_{index}",
            attempt=1,
            status="SUCCESS",
            duration_ms=10.5 + index,
            created_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
        ))
    scale = db.query(m.ScaleDefinition).filter(m.ScaleDefinition.code == "HADS").one()
    for index in range(2):
        db.add(m.ScaleReviewAudit(
            scale_id=scale.id,
            action="APPROVED",
            reviewer=f"reviewer_{index}",
            note="unchanged",
            schema_version="1.0",
            schema_hash=f"hash-{index}",
            created_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
        ))
    db.flush()

    expected_counts = {"audit_log": 3, "agent_run_event": 2, "scale_review_audit": 2}
    for collection, model in models.items():
        stats = backfill.backfill_table(
            db,
            mongo_logs,
            collection=collection,
            model=model,
            batch_size=2,
            after_id=after_ids[collection],
        )
        assert stats["scanned"] == expected_counts[collection]
        assert stats["enqueued"] == expected_counts[collection]
        assert stats["skipped_existing"] == 0

        first_docs = mongo_logs.documents(collection)
        assert len(first_docs) == expected_counts[collection]
        event_ids = {doc["event_id"] for doc in first_docs}
        pg_ids = {
            row.id for row in db.query(model).filter(model.id > after_ids[collection]).all()
        }
        assert event_ids == {f"pg:{collection}:{row_id}" for row_id in pg_ids}

        second = backfill.backfill_table(
            db,
            mongo_logs,
            collection=collection,
            model=model,
            batch_size=2,
            after_id=after_ids[collection],
        )
        assert second["scanned"] == expected_counts[collection]
        assert second["enqueued"] == 0
        assert second["skipped_existing"] == expected_counts[collection]
        assert len(mongo_logs.documents(collection)) == expected_counts[collection]

    audit = db.query(m.AuditLog).filter(
        m.AuditLog.action == "backfill_audit_0"
    ).one()
    assert audit.payload == {"index": 0}
    assert db.is_modified(audit) is False


def test_backfill_dry_run_only_counts_pg_rows(db, patient, mongo_logs):
    from sqlalchemy import func

    backfill = _load_backfill_script()
    after_id = db.query(func.max(m.AuditLog.id)).scalar() or 0
    db.add(m.AuditLog(
        patient_id=patient.id,
        hook="backfill_test",
        action="backfill_dry_run",
        payload={"dry_run": True},
        created_at=datetime(2098, 1, 2, tzinfo=timezone.utc),
    ))
    db.flush()

    stats = backfill.backfill_table(
        db,
        mongo_logs,
        collection="audit_log",
        model=m.AuditLog,
        batch_size=1,
        dry_run=True,
        after_id=after_id,
    )

    assert stats == {"scanned": 1, "enqueued": 0, "skipped_existing": 0}
    assert mongo_logs.documents("audit_log") == []
    assert db.query(m.AuditLog).filter(m.AuditLog.action == "backfill_dry_run").count() == 1

"""AgentRun 指标脚本的 refresh skip 聚合回归测试。"""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

from app.db.models import AuditLog

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "agent_run_metrics", _ROOT / "scripts" / "agent_run_metrics.py"
)
metrics = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(metrics)

_WINDOW_START = datetime(2035, 1, 1, tzinfo=timezone.utc)
_WINDOW_END = datetime(2035, 2, 1, tzinfo=timezone.utc)
_OOH_ID = 999000777
_ERROR_SECRET = "ERROR_DETAIL_MUST_NOT_LEAK_999"
_CONTENT_SECRET = "GENERATED_CONTENT_MUST_NOT_LEAK_999"


def _add_skip(
    db,
    *,
    created_at: datetime,
    trigger: str,
    reason: str,
    retry_after_seconds: int | None = None,
    private: bool = False,
) -> None:
    payload = {"trigger": trigger, "reason": reason}
    if retry_after_seconds is not None:
        payload["retry_after_seconds"] = retry_after_seconds
    detail = None
    if private:
        payload.update({
            "patient_id": 424242,
            "ooh_patient_id": _OOH_ID,
            "error_detail": _ERROR_SECRET,
            "generated_content": _CONTENT_SECRET,
        })
        detail = _ERROR_SECRET
    db.add(AuditLog(
        patient_id=424242,
        hook="auto_refresh",
        action="REFRESH_SKIPPED",
        payload=payload,
        detail=detail,
        created_at=created_at,
    ))


def _seed_skips(db) -> None:
    _add_skip(
        db,
        created_at=datetime(2035, 1, 2, 8, tzinfo=timezone.utc),
        trigger="SCHEDULED",
        reason="ooh_not_configured",
        private=True,
    )
    _add_skip(
        db,
        created_at=datetime(2035, 1, 3, 8, tzinfo=timezone.utc),
        trigger="SCHEDULED",
        reason="ooh_not_configured",
    )
    _add_skip(
        db,
        created_at=datetime(2035, 1, 4, 8, tzinfo=timezone.utc),
        trigger="SCHEDULED",
        reason="already_running",
    )
    _add_skip(
        db,
        created_at=datetime(2035, 1, 5, 8, tzinfo=timezone.utc),
        trigger="MANUAL",
        reason="failure_cooldown",
        retry_after_seconds=30,
    )
    _add_skip(
        db,
        created_at=datetime(2035, 2, 2, 8, tzinfo=timezone.utc),
        trigger="SCHEDULED",
        reason="failure_cooldown",
    )
    _add_skip(
        db,
        created_at=datetime(2034, 12, 31, 8, tzinfo=timezone.utc),
        trigger="MANUAL",
        reason="ooh_not_configured",
    )
    db.flush()


def test_refresh_skips_aggregate_by_trigger_and_reason_without_private_fields(db):
    _seed_skips(db)

    result = metrics.collect_metrics(db, since=_WINDOW_START, until=_WINDOW_END)

    rows = {
        (row["trigger"], row["reason"]): row["count"]
        for row in result["refresh_skips"]
    }
    assert rows == {
        ("MANUAL", "failure_cooldown"): 1,
        ("SCHEDULED", "already_running"): 1,
        ("SCHEDULED", "ooh_not_configured"): 2,
    }
    assert result["refresh_skip_total"] == 4
    assert result["window"]["refresh_skips_time_field"] == "audit_log.created_at"
    for row in result["refresh_skips"]:
        assert set(row) == {"trigger", "reason", "count"}

    serialized = json.dumps(result, ensure_ascii=False)
    assert str(_OOH_ID) not in serialized
    assert "ooh_patient_id" not in serialized
    assert "patient_id" not in serialized
    assert _ERROR_SECRET not in serialized
    assert _CONTENT_SECRET not in serialized


def test_refresh_skips_follow_audit_time_and_trigger_filters(db):
    _seed_skips(db)

    result = metrics.collect_metrics(
        db,
        since=datetime(2035, 1, 3, tzinfo=timezone.utc),
        until=_WINDOW_END,
        trigger=" scheduled ",
    )

    rows = {
        (row["trigger"], row["reason"]): row["count"]
        for row in result["refresh_skips"]
    }
    assert rows == {
        ("SCHEDULED", "ooh_not_configured"): 1,
        ("SCHEDULED", "already_running"): 1,
    }
    assert result["refresh_skip_total"] == 2
    assert result["trigger_filter"] == "SCHEDULED"


def test_refresh_skips_empty_history_returns_empty_collection_and_zero(db):
    result = metrics.collect_metrics(db, since=_WINDOW_START, until=_WINDOW_END)

    assert result["refresh_skips"] == []
    assert result["refresh_skip_total"] == 0
    assert result["runs_by_trigger"] == []
    assert result["failure_reasons"] == []
    assert result["stages_by_trigger_and_name"] == []

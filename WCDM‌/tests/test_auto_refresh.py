"""计划自动刷新服务的单元测试。

覆盖：
- 无计划患者不误判为需要刷新（首次初始化仍由用户显式触发）；
- 最新计划有/无覆盖今天的任务时的过期判定，SKIPPED 任务不计；
- ensure_refresh 的患者级幂等锁（并发只跑一次，第二次返回 skipped）；
- run_scheduled_refresh 只挑选过期患者并复用幂等入口。
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, timedelta

import pytest

from app.adapters.ooh.client import OOHClient, OOHError
from app.config import OOHConfig
from app.services import auto_refresh_service
from conftest import make_task


@pytest.fixture(autouse=True)
def _reset_refresh_runtime_state():
    def _clear():
        with auto_refresh_service._running_lock:
            auto_refresh_service._running_patients.clear()
        cooldowns = getattr(auto_refresh_service, "_failure_cooldown_until", None)
        if cooldowns is not None:
            cooldowns.clear()

    _clear()
    yield
    _clear()


def test_no_plan_means_no_refresh(db, patient):
    # 从未生成过计划：不应自动空跑 LLM
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is False


def test_plan_with_task_covering_today_no_refresh(db, patient, plan):
    today = date.today().isoformat()
    task = make_task(db, patient, plan, "饮食", "今日在期任务")
    task.period_key = today
    db.flush()
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is False


def test_expired_plan_needs_refresh(db, patient, plan):
    # make_task 默认 period_key 为 2026-11-24..2026-11-30，已不覆盖今天
    task = make_task(db, patient, plan, "随访", "过期随访任务")
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is True

    # SKIPPED 任务不参与覆盖判定，跳过之后仍视为需要刷新
    task.status = "SKIPPED"
    db.flush()
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is True


def test_ensure_refresh_idempotent(monkeypatch, patient):
    calls = []
    # 测试环境真实 OOH 凭证为空，需模拟已配置才能进入 pipeline 分支
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)

    class _FakeSession:
        def close(self):
            calls.append("close")

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: _FakeSession())

    def _fake_pipeline(
        db, ooh_patient_id, progress=None, trigger="MANUAL", idempotency_key=None,
        task_id=None,
    ):
        calls.append(("pipeline", ooh_patient_id, idempotency_key, task_id))
        return {"plan_id": 123, "title": "刷新计划", "task_count": 5}

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _fake_pipeline)
    ooh_id = patient.ooh_patient_id

    # 模拟首个生成尚未结束：患者已在运行集合中
    auto_refresh_service._running_patients.add(ooh_id)
    skipped = auto_refresh_service.ensure_refresh(ooh_id)
    assert skipped == {"status": "skipped", "reason": "already_running"}
    assert not any(c[0] == "pipeline" for c in calls)
    auto_refresh_service._running_patients.discard(ooh_id)

    # 正常触发：复用 run_full_pipeline，并在结束后释放锁、关闭会话
    outcome = auto_refresh_service.ensure_refresh(
        ooh_id, idempotency_key="request-1", task_id="task-10001"
    )
    assert outcome["status"] == "done"
    assert outcome["result"]["plan_id"] == 123
    assert ("pipeline", ooh_id, "request-1", "task-10001") in calls
    assert "close" in calls
    assert auto_refresh_service.is_refresh_running(ooh_id) is False

    # 非幂等入口同样需要透传，确保首次生成在请求线程外落库 task_id
    outcome = auto_refresh_service.ensure_refresh(ooh_id, task_id="task-10002")
    assert outcome["status"] == "done"
    assert ("pipeline", ooh_id, None, "task-10002") in calls
    assert auto_refresh_service.is_refresh_running(ooh_id) is False


def test_list_patients_needing_refresh_includes_expired(db, patient, plan):
    # patient + plan + 一条过期任务 → 该患者应进入候选
    make_task(db, patient, plan, "随访", "过期随访任务")
    ooh_ids = [p.ooh_patient_id for p in auto_refresh_service.list_patients_needing_refresh(db)]
    assert patient.ooh_patient_id in ooh_ids


def test_list_patients_needing_refresh_excludes_no_plan(db, patient):
    # 只有患者、没有计划：首次初始化不在自动刷新候选内
    ooh_ids = [p.ooh_patient_id for p in auto_refresh_service.list_patients_needing_refresh(db)]
    assert patient.ooh_patient_id not in ooh_ids


def test_run_scheduled_refresh_uses_idempotent_entry(db, monkeypatch, patient, plan):
    # patient + plan + 过期任务，确保定时入口会把该患者交给幂等的 ensure_refresh
    make_task(db, patient, plan, "随访", "过期随访任务")
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    # 定时入口内部自建会话：指向测试事务会话，使其能读到未提交的夹具数据
    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: db)
    triggered = []
    triggers = []
    idempotency_keys = []

    def _fake_ensure(
        ooh_patient_id, progress=None, trigger="MANUAL", idempotency_key=None
    ):
        triggered.append(ooh_patient_id)
        triggers.append(trigger)
        idempotency_keys.append(idempotency_key)
        return {"status": "done", "result": {}}

    monkeypatch.setattr(auto_refresh_service, "ensure_refresh", _fake_ensure)
    stats = auto_refresh_service.run_scheduled_refresh()

    assert patient.ooh_patient_id in triggered
    assert triggers == ["SCHEDULED"]
    assert idempotency_keys == [f"scheduled:{patient.ooh_patient_id}:plan:{plan.id}"]
    assert stats["candidates"] == len(triggered)
    assert stats["done"] == stats["candidates"]
    assert stats["failed"] == 0


# ---------------------------------------------------------- OOH 凭证缺失保护
def test_ooh_configured_reflects_settings(monkeypatch):
    monkeypatch.setattr(auto_refresh_service.settings.ooh, "base_url", "https://x")
    monkeypatch.setattr(auto_refresh_service.settings.ooh, "app_id", "app-1")
    monkeypatch.setattr(auto_refresh_service.settings.ooh, "private_key_base64", "abc")
    assert auto_refresh_service.ooh_configured() is True

    monkeypatch.setattr(auto_refresh_service.settings.ooh, "app_id", "")
    assert auto_refresh_service.ooh_configured() is False


def test_ensure_refresh_skips_when_ooh_missing(monkeypatch, patient):
    # 凭证缺失：不进 pipeline、不占运行锁，直接返回带原因的 skipped
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: False)

    def _boom(*a, **k):
        raise AssertionError("凭证缺失时不应调用 pipeline")

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _boom)
    ooh_id = patient.ooh_patient_id

    outcome = auto_refresh_service.ensure_refresh(ooh_id)
    assert outcome == {"status": "skipped", "reason": "ooh_not_configured"}
    assert auto_refresh_service.is_refresh_running(ooh_id) is False


def test_run_scheduled_refresh_short_circuits_when_ooh_missing(monkeypatch):
    # 凭证缺失：定时任务整体跳过，不建会话、不扫描、不逐个空跑
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: False)

    def _boom():
        raise AssertionError("凭证缺失时不应创建数据库会话")

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", _boom)
    stats = auto_refresh_service.run_scheduled_refresh()
    assert stats == {"candidates": 0, "done": 0, "skipped": 0, "failed": 0}


def test_ooh_client_raises_friendly_error_when_unconfigured():
    # 显式传入空配置（不依赖全局 config.yaml 是否已填凭证）：
    # 应把底层 deserialize 异常转成明确的中文配置提示
    with pytest.raises(OOHError) as exc:
        OOHClient(OOHConfig())
    assert "凭证未配置" in str(exc.value)


# ---------------------------------------------------------- 失败冷却与可靠性
def test_failed_refresh_enters_cooldown(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    monkeypatch.setattr(
        auto_refresh_service.settings.agent,
        "refresh_failure_cooldown_seconds",
        60,
    )

    class _FakeSession:
        def close(self):
            pass

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: _FakeSession())
    calls = []
    failure = RuntimeError("pipeline failed")

    def _fake_pipeline(db, ooh_patient_id, progress=None, trigger="MANUAL"):
        calls.append(ooh_patient_id)
        if len(calls) == 1:
            raise failure
        return {"plan_id": 123}

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _fake_pipeline)
    ooh_id = 999000101

    with pytest.raises(RuntimeError) as exc_info:
        auto_refresh_service.ensure_refresh(ooh_id)
    assert exc_info.value is failure
    assert auto_refresh_service.is_refresh_running(ooh_id) is False

    skipped = auto_refresh_service.ensure_refresh(ooh_id)

    assert skipped["status"] == "skipped"
    assert skipped["reason"] == "failure_cooldown"
    assert 0 < skipped["retry_after_seconds"] <= 60
    assert calls == [ooh_id]

    now[0] += 61
    retried = auto_refresh_service.ensure_refresh(ooh_id)
    assert retried["status"] == "done"
    assert calls == [ooh_id, ooh_id]


def test_force_bypasses_failure_cooldown(monkeypatch):
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    monkeypatch.setattr(
        auto_refresh_service.settings.agent,
        "refresh_failure_cooldown_seconds",
        60,
    )

    class _FakeSession:
        def close(self):
            pass

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: _FakeSession())
    calls = []

    def _fake_pipeline(db, ooh_patient_id, progress=None, trigger="MANUAL"):
        calls.append(ooh_patient_id)
        if len(calls) == 1:
            raise RuntimeError("first attempt failed")
        return {"plan_id": 124}

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _fake_pipeline)
    ooh_id = 999000102

    with pytest.raises(RuntimeError):
        auto_refresh_service.ensure_refresh(ooh_id)
    outcome = auto_refresh_service.ensure_refresh(ooh_id, force=True)

    assert outcome["status"] == "done"
    assert outcome["result"]["plan_id"] == 124
    assert calls == [ooh_id, ooh_id]


def test_successful_refresh_clears_failure_cooldown(monkeypatch):
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    monkeypatch.setattr(
        auto_refresh_service.settings.agent,
        "refresh_failure_cooldown_seconds",
        60,
    )

    class _FakeSession:
        def close(self):
            pass

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: _FakeSession())
    calls = []

    def _fake_pipeline(db, ooh_patient_id, progress=None, trigger="MANUAL"):
        calls.append(ooh_patient_id)
        if len(calls) == 1:
            raise RuntimeError("first attempt failed")
        return {"plan_id": 125}

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _fake_pipeline)
    ooh_id = 999000103

    with pytest.raises(RuntimeError):
        auto_refresh_service.ensure_refresh(ooh_id)
    assert auto_refresh_service.ensure_refresh(ooh_id, force=True)["status"] == "done"

    # 强制重试成功后，冷却应立即解除；普通调度无需再等待剩余冷却时间
    outcome = auto_refresh_service.ensure_refresh(ooh_id)

    assert outcome["status"] == "done"
    assert calls == [ooh_id, ooh_id, ooh_id]


def test_session_creation_failure_releases_running_lock(monkeypatch):
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    failure = RuntimeError("database unavailable")

    def _failed_session():
        raise failure

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", _failed_session)
    ooh_id = 999000104

    with pytest.raises(RuntimeError) as exc_info:
        auto_refresh_service.ensure_refresh(ooh_id)

    assert exc_info.value is failure
    assert auto_refresh_service.is_refresh_running(ooh_id) is False


def test_force_does_not_bypass_already_running_lock(monkeypatch):
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)

    def _boom(*args, **kwargs):
        raise AssertionError("已有生成任务时不应再次调用 pipeline")

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _boom)
    ooh_id = 999000105
    auto_refresh_service._running_patients.add(ooh_id)

    outcome = auto_refresh_service.ensure_refresh(ooh_id, force=True)

    assert outcome == {"status": "skipped", "reason": "already_running"}


def test_manual_agent_run_force_bypasses_cooldown_and_reports_retry_after(monkeypatch):
    from types import SimpleNamespace

    from app.web.routes import api

    patient_id = 999000107
    monkeypatch.setattr(api.deps, "get_current_p_id", lambda _request: patient_id)
    monkeypatch.setattr(auto_refresh_service, "is_refresh_running", lambda _id: False)
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    calls = []

    def _ensure_refresh(
        _id, progress=None, force=False, trigger="MANUAL", idempotency_key=None
    ):
        calls.append((force, idempotency_key))
        return {
            "status": "skipped",
            "reason": "failure_cooldown",
            "retry_after_seconds": 120,
        }

    monkeypatch.setattr(auto_refresh_service, "ensure_refresh", _ensure_refresh)

    class _ImmediateThread:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(api.threading, "Thread", _ImmediateThread)
    request = SimpleNamespace(
        session={}, headers={"Idempotency-Key": " request-force-1 "}
    )

    response = api.run_agent(request, auto=False, force=True)
    progress = api.agent_progress(response["run_id"], request)

    assert calls == [(True, "request-force-1")]
    assert progress["status"] == "error"
    assert "120" in progress["error"]
    assert "冷却" in progress["error"]

    long_request = SimpleNamespace(session={}, headers={"Idempotency-Key": "x" * 129})
    with pytest.raises(api.HTTPException) as exc_info:
        api.run_agent(long_request, auto=False, force=False)
    assert exc_info.value.status_code == 400
    assert calls == [(True, "request-force-1")]


def test_postgres_advisory_lock_blocks_another_worker(monkeypatch):
    from app.db.connection import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL advisory lock 仅在 PG 环境验证")

    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    ooh_id = 999000106
    first_entered = threading.Event()
    release_first = threading.Event()
    calls = []
    outcomes = []
    errors = []

    def _fake_pipeline(db, patient_id, progress=None, trigger="MANUAL"):
        calls.append(patient_id)
        # 真实 pipeline 会提交事务；锁不能依赖 pipeline 事务仍然打开
        db.commit()
        if len(calls) == 1:
            first_entered.set()
            if not release_first.wait(5):
                raise TimeoutError("首个 pipeline 等待超时")
        return {"plan_id": 126}

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _fake_pipeline)

    def _run_first():
        try:
            outcomes.append(auto_refresh_service.ensure_refresh(ooh_id))
        except BaseException as exc:  # pragma: no cover - 失败时用于报告线程异常
            errors.append(exc)

    worker = threading.Thread(target=_run_first, name="auto-refresh-lock-test")
    worker.start()
    try:
        assert first_entered.wait(5), "首个 pipeline 未按时进入"
        # 模拟另一个进程：移除本进程内存标记，只保留 PG 跨进程互斥
        with auto_refresh_service._running_lock:
            auto_refresh_service._running_patients.discard(ooh_id)

        second = auto_refresh_service.ensure_refresh(ooh_id)

        assert second == {"status": "skipped", "reason": "already_running"}
        assert len(calls) == 1
    finally:
        release_first.set()
        worker.join(5)

    assert not worker.is_alive()
    assert errors == []
    assert outcomes[0]["status"] == "done"


def test_postgres_advisory_lock_released_after_pipeline_error(monkeypatch):
    from sqlalchemy import create_engine, text

    from app.db.connection import engine

    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL advisory lock 仅在 PG 环境验证")

    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    ooh_id = 999000107
    failure = RuntimeError("pipeline exploded")

    def _failing_pipeline(db, patient_id, progress=None, trigger="MANUAL"):
        db.commit()
        raise failure

    monkeypatch.setattr(
        auto_refresh_service.agent_service,
        "run_full_pipeline",
        _failing_pipeline,
    )

    with pytest.raises(RuntimeError) as exc_info:
        auto_refresh_service.ensure_refresh(ooh_id)

    assert exc_info.value is failure
    assert auto_refresh_service.is_refresh_running(ooh_id) is False

    # 用独立数据库会话验证锁确实已释放，而不是仅靠进程内标记判断
    other_engine = create_engine(auto_refresh_service.settings.database.dsn)
    try:
        with other_engine.connect() as other_connection:
            acquired = other_connection.execute(
                text("SELECT pg_try_advisory_lock(:patient_id)"),
                {"patient_id": ooh_id},
            ).scalar()
            assert acquired is True
            other_connection.execute(
                text("SELECT pg_advisory_unlock(:patient_id)"),
                {"patient_id": ooh_id},
            )
            other_connection.commit()
    finally:
        other_engine.dispose()


def test_recent_failed_run_creates_cross_process_cooldown(monkeypatch, db, patient):
    from datetime import datetime, timezone

    from app.db.models import AgentRun

    now = datetime.now(timezone.utc)
    db.add(AgentRun(
        trace_id="test-cross-process-cooldown",
        ooh_patient_id=patient.ooh_patient_id,
        trigger="MANUAL",
        status="FAILED",
        started_at=now - timedelta(seconds=5),
        finished_at=now,
        error_code="PIPELINE_ERROR",
        error_message="recent failure",
    ))
    db.flush()
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        auto_refresh_service.settings.agent,
        "refresh_failure_cooldown_seconds",
        300,
    )

    def _boom(*_args, **_kwargs):
        raise AssertionError("最近失败的 AgentRun 应在另一进程同样触发冷却")

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _boom)

    outcome = auto_refresh_service.ensure_refresh(patient.ooh_patient_id)

    assert outcome["status"] == "skipped"
    assert outcome["reason"] == "failure_cooldown"
    assert 0 < outcome["retry_after_seconds"] <= 300


# ---------------------------------------------------------- skipped 审计
class _RecordingAuditSession:
    def __init__(self):
        self.info = {}
        self.commits = 0
        self.closed = False

    def query(self, *_args, **_kwargs):
        return self

    def filter(self, *_args, **_kwargs):
        return self

    def scalar(self):
        return 424242

    def commit(self):
        self.commits += 1
        from app.services.mongo_log_service import _dispatch_pending_logs

        _dispatch_pending_logs(self)

    def rollback(self):
        pass

    def close(self):
        self.closed = True


@pytest.mark.parametrize(
    "reason", ["ooh_not_configured", "already_running", "failure_cooldown"]
)
def test_early_skip_persists_privacy_safe_audit(monkeypatch, reason, mongo_logs):
    ooh_id = 999000777
    monkeypatch.setattr(
        auto_refresh_service, "ooh_configured", lambda: reason != "ooh_not_configured"
    )
    if reason == "already_running":
        auto_refresh_service._running_patients.add(ooh_id)
    elif reason == "failure_cooldown":
        auto_refresh_service._failure_cooldown_until[ooh_id] = time.monotonic() + 30

    sessions = []

    def _session_factory():
        session = _RecordingAuditSession()
        sessions.append(session)
        return session

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", _session_factory)

    outcome = auto_refresh_service.ensure_refresh(ooh_id, trigger=" scheduled ")

    assert outcome["status"] == "skipped"
    assert outcome["reason"] == reason
    rows = mongo_logs.find_documents("audit_log", {
        "hook": "auto_refresh",
        "action": "REFRESH_SKIPPED",
    })
    assert len(rows) == 1
    assert len(sessions) == 1
    assert sessions[0].commits == 1
    assert sessions[0].closed is True

    row = rows[0]
    assert row["hook"] == "auto_refresh"
    assert row["action"] == "REFRESH_SKIPPED"
    assert row["patient_id"] == 424242
    assert row["patient_id"] != ooh_id
    assert row["detail"] is None
    assert row["payload"]["trigger"] == "SCHEDULED"
    assert row["payload"]["reason"] == reason
    assert set(row["payload"]) <= {"trigger", "reason", "retry_after_seconds"}
    if reason == "failure_cooldown":
        assert row["payload"]["retry_after_seconds"] == outcome["retry_after_seconds"]
    else:
        assert "retry_after_seconds" not in row["payload"]
    serialized = json.dumps(row["payload"], ensure_ascii=False)
    assert str(ooh_id) not in serialized


def test_db_failure_cooldown_audit_uses_internal_patient_id(
    monkeypatch, db, patient, mongo_logs
):
    from datetime import datetime, timezone

    from app.db.models import AgentRun

    now = datetime.now(timezone.utc)
    db.add(AgentRun(
        trace_id="test-db-cooldown-skip-audit",
        ooh_patient_id=patient.ooh_patient_id,
        trigger="MANUAL",
        status="FAILED",
        started_at=now - timedelta(seconds=5),
        finished_at=now,
        error_code="PIPELINE_ERROR",
        error_message="must-not-leak-secret-error",
    ))
    db.flush()
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: db)
    monkeypatch.setattr(
        auto_refresh_service.settings.agent,
        "refresh_failure_cooldown_seconds",
        300,
    )

    outcome = auto_refresh_service.ensure_refresh(
        patient.ooh_patient_id, trigger=" api "
    )

    assert outcome["reason"] == "failure_cooldown"
    rows = mongo_logs.find_documents("audit_log", {
        "hook": "auto_refresh",
        "action": "REFRESH_SKIPPED",
        "patient_id": patient.id,
    })
    assert len(rows) == 1
    row = rows[0]
    assert row["patient_id"] == patient.id
    assert row["patient_id"] != patient.ooh_patient_id
    assert row["detail"] is None
    assert row["payload"] == {
        "trigger": "API",
        "reason": "failure_cooldown",
        "retry_after_seconds": outcome["retry_after_seconds"],
    }
    assert "must-not-leak-secret-error" not in json.dumps(
        {"payload": row["payload"], "detail": row["detail"]}, ensure_ascii=False
    )


def test_skip_audit_session_failure_does_not_change_return(monkeypatch):
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: False)
    attempts = []

    def _broken_session():
        attempts.append("called")
        raise RuntimeError("database secret detail")

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", _broken_session)

    outcome = auto_refresh_service.ensure_refresh(999000778)

    assert outcome == {"status": "skipped", "reason": "ooh_not_configured"}
    assert attempts == ["called"]
